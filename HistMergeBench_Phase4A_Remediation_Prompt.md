# HistMergeBench Phase 4A-R1 — Independent audit remediation
Date: 2026-12-18
Decision: NOT APPROVED for Phase 4B. Original Mac test suite and independent Linux rerun pass, but additional adversarial probes reveal core correctness defects.

## Observed evidence
The independent reviewer verified all 22 entries of the 23-entry review archive, extracted a separate copy, ran all 12 original tests (including 1,200 cases), and reproduced byte-identical Mac and Linux golden JSON. Linux CPython 3.12.16 x86_64 test run took 5.373s and exited 0. New synthetic-only probes exposed:
1. Scope(complete_attestation="false", source_states=None) accepted and produced PASS on a valid nonempty row. Non-boolean truthy values must never authorize complete scope.
2. Observation(role="exploratory", source_identity="synthetic_assignment") rejected. The actual Train-Ticket pilot uses artificial source assignments to real measured rows. Dataset role is independent of source identity origin.
3. Reversing two identical expected source states changes the evaluation fingerprint while leaving output statuses and semantics unchanged.
4. OracleResult.from_dict accepted K=999, N=1, compliance=999/1, status PASS. A canonical shape is not scientific validity.
5. An evaluation containing one synthetic-role and one reserved-role row with the same dataset/scenario/scope identity returned PASS. Synthetic probe rows only; no reserved file was accessed.
6. A duplicate raw request with the same original provenance and request ID, assigned to a second file-order scope, was accepted when the two scopes were passed to validate_disjoint and then evaluated independently. The scope-only validator cannot establish nonoverlapping raw cohorts.
7. open_exploratory accepted a synthetic symlink named 000.csv pointing to a different synthetic file and invoked a mock opener. No real dataset was accessed. The current guard checks ID and basename but does not establish actual path/identity/provenance. It must not be presented as an OS-wide restriction.

## Task
Implement **Phase 4A-R1 only**, on the Mac. Preserve the old review archive and original validation artifacts as audit history. Do not start Phase 4B, read real data, download any dataset, run PromQL, profile resources, or conduct experiments. Use synthetic inputs and mocked I/O only. Retain all original scientific requirements and tests. Do not loosen assertions, silently reclassify errors, or tamper with prior test logs.

### R1 — Completeness and strict model validation
- Require type(complete_attestation) is bool; reject "false", "true", 0, 1, None, and arbitrary objects. Only literal True is a producer attestation when source_states=None. False must produce UNDEFINED_INCOMPLETE for an otherwise valid complete-unknown nonempty scope.
- Require source_states to be None or a tuple of validated immutable SourceState objects, with unique IDs; distinguish complete empty, missing, incomplete, zero-request, and unknown. Invalid input raises ValidationError (rather than accidental TypeError or truthiness-based status).
- Validate scope/contract/row types and enum/schema fields. Cover invalid JSON input through from_dict, not just direct constructors.
- Do not invent missing request counts or implicitly complete a scope.

### R2 — Separate dataset role and source identity
- Dataset role is synthetic/exploratory/reserved; source_identity is synthetic_assignment/real_source. A real measured exploratory record with artificial source label must be admissible with correct provenance (no real data needed to test). Keep synthetic fixtures clearly identified.
- Make a scope role explicit or validate an equivalent invariant: all rows in a scope have the same compatible declared dataset role. Reject mixed roles and ensure planned phase-specific access policies prohibit evaluating reserved data in 4A validation. If model can represent reserved metadata, distinguish representability versus authorization; do not load it.
- Document original source ID versus assigned source label semantics. Preserve source-local IDs and row origins. Test role mismatch, synthetic assignment of exploratory rows, and real-source exploratory rows with synthetic fixture values (not actual data).

### R3 — Canonical deterministic fingerprints
- Treat expected source-state ordering as semantically unordered. Canonically order by source ID before hashing and serializing the scope, preserving byte-identical hashes under equivalent order permutations.
- Preserve original latency text/unit as provenance-sensitive fields, as already documented. Keep output deterministic across row order, source-state order, serialization round trip and runs. A real semantic change (counts, threshold, source status, provenance) must alter input fingerprint. Do not claim invariance under rewritten provenance.
- If serialization schema changes, explicitly version it and document old/new fingerprint and result migration; preserve old artifacts and rerun the new golden fixture. Do not insist on matching old fingerprint if schema legitimately changes.

### R4 — Validate deserialized oracle result semantics
- Reject invalid schema versions, unknown status/reason, noninteger (including bool) counts, K<0, N<0, K>N, malformed rational values, zero/negative denominator, compliance outside [0,1], and inconsistent K/N/compliance.
- Enforce defined PASS/BREACH with N>0 and exact rational ratio; UNDEFINED_EMPTY with K=N=0 and null ratio; UNDEFINED_INCOMPLETE with null full-scope counts/ratio and appropriate reason code.
- Ensure result status agrees with exact contract target using the contract (explicitly supply the contract to a verifier or serialize its exact target and threshold). A serialized PASS for K/N below q must be rejected. Preserve exact IDs, type requirements, source states and valid fingerprint shape. Be clear that a hash-shaped string alone does not authenticate input data; optional verification against source inputs must compare recomputed results/fingerprint.
- Require independent negative mutation tests for serialized results and round-trip tests for all supported statuses.

### R5 — Validate nonoverlapping cohort membership
- Keep the existing scope overlap check. Add a batch/cohort membership validator accepting scopes and their raw observations. Verify unique dataset/scenario/scope keys, correct membership and stable per-request identity namespace and original provenance across disjoint file-order cohorts. Reject repeated origin/request IDs across nonoverlapping cohorts, including when the scope label or synthetic source assignment changes. A duplicated unique source record disguised with a new observation ID must not pass if same provenance identifies the raw record. Legitimate distinct requests with identical latency values must remain separate.
- Reject mismatched scope keys and missing per-cohort input unless explicitly represented as incomplete. Preserve existing half-open time interval semantics. Overlapping temporal windows remain out of scope; do not force record-level identity uniqueness across unrelated datasets/scenarios.
- Expose the validator as a required downstream pipeline step for pilot cohorts, not merely a function never called. Demonstrate with a small synthetic batch and tests.

### R6 — Harden the dataset access boundary
- Keep explicit 000–011 allowlist; reject reserved 012–279, unknown/ambiguous IDs, unauthorized roles and path-ID mismatch before opening content.
- Bind allowed paths to an explicitly configured trusted exploratory root and pinned source-manifest identity. Reject traversal and symbolic link aliases before invoking the content opener (including synthetic mocked alias test). Avoid assuming arbitrary files with an allowed basename are authorized. Document boundary assumptions and limitations (e.g. portable no-symlink/root validation vs filesystem races); no claim of global filesystem read control.
- Verify pinned Git blob SHA-1 and expected size on permitted bytes before parsing or yielding records. No actual exploratory replay in R1: use synthetic temporary fixture bytes with mock manifests/expected hashes, and test mismatched bytes, unauthorized root, aliases, noncanonical paths and pre-I/O rejection. Avoid returning an unverified file handle as a trusted dataset. Never open any actual held-out file to test guard.
- Separate test fixtures from real manifest and reserve source manifest unchanged. Report optional actual parity SKIPPED.

## Mandatory evidence
- Rerun all original tests (including 1,200 seeded cases), plus explicit regression tests for each of the seven observed defects and additionally invalid schema/result mutations and role/batch path checks described above. Use integer-generated decimal target strings where convenient instead of writing decimal strings from binary float in reference tests. No test may silently skip.
- Include independent assertions for the defect reproductions and logs indicating before/after behavior. All tests must execute on Mac; record actual counts/exit codes/seed.
- Repeat end-to-end example twice. Compare exact bytes and independently compute golden K/N=195/200=39/40; 0.95 PASS and 0.99 BREACH. If a schema change modifies fingerprints, explain why with new version and regression tests. Do not change golden truth.
- Ensure Phase 3E validation package and original Phase 4A review ZIP remain unchanged. No raw third-party data or final campaign.
- Update docs/phase4a ORACLE_SPEC, DATA_MODEL, LIMITATIONS to reflect actual contracts and security boundary. Create versioned checkpoint under artifacts/phase4ar1, including FINAL_DECISION.md, VALIDATION_REPORT.md, VALIDATION_RESULTS.json, TEST_LOG.txt, ENVIRONMENT.json, SYNTHETIC_RESULTS.json, FILE_MANIFEST.json. Artifacts must distinguish original audit evidence from remediation. Generate checksum manifest after finalization, using exact paths, excluding self, caches and raw data.
- Make HistMergeBench_Phase4A_R1_Review.zip with all code, regression tests, fixture metadata, docs, and new artifacts listed in its manifest plus manifest itself. Verify every entry byte-for-byte and SHA-256, no symlinks/path traversal/duplicates, no raw traces or environment files with secrets. Preserve original relative directory structure.

## Acceptance gate
Recommend PASS only if all original G1–G7 and every R1–R6 correction pass. If anything fails, report it and stop. Return the ZIP and concise summary (tests, cases, actual exit codes, which defects fixed, changes in schema/fingerprints, open limitations, holdout integrity). Do not advance to Phase 4B until independent ChatGPT review.

Begin Phase 4A-R1 now.
