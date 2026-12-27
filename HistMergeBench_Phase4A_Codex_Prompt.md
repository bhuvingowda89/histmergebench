# Codex implementation prompt — Paper 13 / HistMergeBench / Phase 4A

## Role and objective

Act as a research software engineer implementing **Phase 4A only: Ground-Truth Oracle and Benchmark Data Model** for:

**HistMergeBench: An Empirical Evaluation of Latency SLO Decision Correctness Under Heterogeneous Histogram Aggregation**

The research objective is to quantify how histogram heterogeneity, aggregation order, resolution and migration affect SLO decisions and measured resource costs. This is a decision-centric empirical benchmark, not a claim of a novel histogram-merging algorithm. Correctness, reproducibility, and scientific validity take precedence over implementation convenience.

Implement, run, and validate the actual code on the current Mac workspace. Do not merely describe what you would implement. Read the repository's AGENTS.md and inspect its current structure before modifying anything. Use the existing convention if a project already exists; otherwise create a minimal Python package named histmergebench. Do not discard unrelated work.

## 1. Scope and hard constraints

Phase 3E is CONDITIONAL GO for bounded implementation, NOT approval for final experiments. The Phase 3E checkpoint is the source of truth. If available locally, inspect `HistMergeBench_Phase3E_Validation.zip` and `PHASE_3E_DECISION.md`. Keep them unchanged. Preserve their source manifest and exploratory status.

- Use Python 3.11+ (prefer the installed, documented version); standard library for core runtime; a small test-only dependency is acceptable if already available or explicitly justified. No GPU or external services.
- Do not download, inspect, import, sample, or evaluate the reserved Train-Ticket files **012.csv through 279.csv**, including if already present locally. Role metadata alone may be read from the existing source manifest. Do not glob or enumerate dataset contents as a way to discover reserved raw inputs.
- Files 000–011 are exploratory only. Synthetic fixtures are required. An optional local-only parity check of explicitly allowlisted exploratory files is permitted only if the previous pinned hashes are verified. No dataset download or network use is needed for Phase 4A.
- Do not access GenTD26 raw data, resolve its license, or change its earlier extraction. It remains an open research gate.
- No histogram bucketing, interpolation, merge implementation, PromQL execution, migration experiments, TSDB resource profiling, large workloads, statistical comparisons, manuscript writing, or final campaign. Those belong to subsequent phases.
- Do not tune thresholds or generate claims of effectiveness. All Phase 4A outputs are correctness-validation artifacts, not empirical paper results.
- Do not modify existing git history, publish anything, or include raw third-party datasets in artifacts.
- If a constraint prevents correct implementation, stop and report the blocker rather than silently weaken the requirement.

## 2. Ground-truth semantics

For a complete, nonempty set of valid raw request observations W, a fixed latency threshold T and a compliance target q:

    N = number of observations in W
    K = number of observations whose latency <= T
    compliance = K / N
    PASS if K / N >= q; BREACH otherwise

Use inclusive latency and compliance boundaries. For a target represented as the exact rational a/b, decide by integer cross multiplication, K*b >= N*a. Preserve K and N; the decimal display or float compliance is informational only and must never drive the oracle decision.

### Numerical contract

- Canonical latency unit = seconds, explicitly tagged at input boundaries. Support at least seconds and milliseconds; microseconds if useful.
- Parse finite decimal strings (including scientific notation) exactly, or use an equivalently lossless representation. Use rational arithmetic or integer cross-products for oracle comparisons. Do not round to a fixed time resolution unless exact representability has been verified. Avoid ambient decimal-context rounding.
- Define and enforce a deliberate policy for binary floating-point input: prefer rejecting float values at the exact oracle boundary and require a validated decimal text input. Do not silently convert via a lossy representation.
- Accept finite zero and positive latency. Reject negative latency, NaN, infinity, empty/malformed numeric values, unsupported units, and ambiguous missing fields. Reject negative/nonfinite thresholds and q outside [0,1]. Require q to be explicit.
- Preserve equality at the threshold and q. No epsilon or tolerance may change the exact ground-truth decision. Phase 3E used a numerical tolerance for estimated PromQL values; that tolerance must not leak into the oracle.

### Completeness and validity

Distinguish at minimum:

1. Complete nonempty scope: PASS or BREACH.
2. Complete input with N=0: UNDEFINED_EMPTY; no ratio and no pass/breach.
3. An expected, required source or input partition is missing/incomplete, regardless of available requests: UNDEFINED_INCOMPLETE; no truth decision for the complete scope.
4. Invalid, conflicting or duplicate observation data: explicit validation failure, not a silently filtered benchmark window.

An explicitly complete source with zero observations is not a missing source; empty scope is different from unknown/incomplete scope. Unobserved request counts are unknown, not zero. Never normalize the oracle over remaining visible sources when the intended scope is incomplete. Any observed-only diagnostic counts for incomplete input must be clearly labeled and cannot become an exact full-scope oracle result.

For raw input in which no expected source manifest exists, the input producer must explicitly attest the declared scope is complete; otherwise completeness is unknown. No routine should infer completeness solely from nonempty rows.

## 3. Benchmark data contracts

Use typed immutable data structures (or an equivalent validated design), with stable IDs and explicit schema version. Adapt naming to existing project style but preserve the following semantics.

### Observation

- Dataset ID and role (synthetic/exploratory/reserved designation).
- Scenario ID; explicit cohort ID or time-window membership.
- Unique request/observation identifier within the declared identity namespace; source ID.
- Original latency text and original unit, plus canonical exact latency.
- Optional timestamp with explicit unit / time representation and semantics where present.
- Provenance reference, including row number or source-local identifier where applicable. Synthetic source assignment must be distinguished from real source identity.

Do not generate invented timestamps for file-order cohorts. Do not collapse duplicates merely because durations and timestamps are identical. Reject duplicate observation IDs in the same evaluation scope, including conflicting duplicates.

### Scope / Cohort

- Stable dataset, scenario, scope/cohort ID, and scope kind (file-order cohort versus timestamped window).
- Explicit expected source IDs and observed/completed/missing source status. Reject unexpected source IDs unless scope explicitly includes them.
- For a timestamped window, use an explicitly documented half-open interval [start,end), with exact timestamp comparisons and a stated event-time interpretation. No rate or counter extrapolation. Reject missing timestamp in time-window mode and prevent double assignment across adjacent non-overlapping windows.
- Keep file-order cohorts and time windows distinct. If a file-order cohort has an optional timestamp, it must not be interpreted as a chronological window.
- File-order pilot cohorts must not overlap; overlapping temporal windows may be supported later if explicitly modeled, not by accidental duplicate assignment.
- Scenario and cohort identities must stay attached to results so downstream analyses can cluster correlated decisions.

### SLO contract

- Stable contract ID; exact nonnegative threshold with explicit unit; exact compliance target in [0,1].
- Preset corrected exploratory grid: thresholds 100, 150, 175, 200, 300 ms; targets 0.95 and 0.99. The grid is configuration, not hard-coded to only those values.
- A contract is independent of the estimator, histogram schema, resource budget or source layout.
- Evaluate the same immutable observations with multiple contracts; do not mutate, resample or repartition the data per contract.

### Oracle result

- Scope and contract IDs, status, exact numerator K, denominator N for complete scopes, compliance representation when defined, source completeness information, reason code, and provenance/config identifiers.
- Preserve integer counts and exact rational representation even if a decimal approximation is serialized for display. Undefined decisions must not be encoded as zero, NaN, PASS, or BREACH.
- Provide deterministic, schema-versioned JSON-compatible serialization (explicit exact decimal or numerator/denominator representations; no nonstandard NaN/Infinity). Stable ordering, documented unit semantics, meaningful validation errors, round-trip tests, and a deterministic fingerprint over canonical evaluation inputs. Keep volatile execution timestamps separate from semantic fingerprints.
- Define minimal interfaces for downstream phases, but do not implement histogram-specific adapters or estimate decisions.

## 4. Reproducibility and data access guard

- Add a small explicit synthetic fixture set checked into the repo, with hand-calculated expected results independent of the oracle implementation.
- Implement a provenance/role guard that rejects reserved dataset requests before any raw input is opened. Use an explicit allowlist for optional exploratory parity, not a blacklist that accepts unrecognized files. Test this guard with mock file access or equivalent instrumentation proving refusal happens before I/O. Reject unknown dataset roles and ambiguous file IDs. Do not log raw data.
- If the existing Phase 3E Train-Ticket exploratory files are available locally, optionally verify only those explicitly named 000–011 and reproduce the exact corrected grid oracle counts with the historical extraction recipe (first 2,000 CSV data records in file order, requiring every selected latency to be valid, then 10 file-order cohorts of 200). Do not silently replace invalid early rows with later rows; the original replay expects selected rows to be valid and fails otherwise. Keep earlier 80/20 assignment deterministic (index divisible by five belongs to B), while the oracle is invariant to reassignment.
- Expected exploratory parity, if attempted: files 000–005, 355 PASS and 245 BREACH; files 006–011, 348 PASS and 252 BREACH, with 600 correlated decisions per sample. Any discrepancy must be reported; do not adjust the inputs to obtain expected totals. Do not claim independent scenarios from each cohort. This parity check is optional; skipped is not passed.
- Record package/software versions, platform/architecture, command, random seeds, input fingerprints, and any exclusions or skipped checks.

## 5. Mandatory tests and validation

Create independent hand-calculated unit cases and deterministic property/metamorphic tests. Run them on the Mac; report actual counts and output.

### Golden oracle cases

- 195 of 200 observations within a 300 ms threshold, q=0.95: 195/200=0.975, PASS; q=0.99: BREACH. The Phase 3E synthetic observations are A: 80 x 150 ms, 20 x 280 ms; B: 80 x 150 ms, 15 x 240 ms, 5 x 500 ms.
- 19/20 at exactly q=0.95: PASS; 18/20: BREACH.
- A value equal to T is counted; values infinitesimally above and below an exact decimal threshold are classified correctly, even when binary floats would collapse the distinction.
- All requests within threshold, none within threshold, singleton, zero latency/threshold, q=0 and q=1, and highly uneven source sizes.
- Identical decimal values expressed in seconds and milliseconds produce identical classifications, including exponent notation and precision-sensitive inputs.
- Explicit empty complete scope; missing required source; complete zero-request source combined with a nonempty complete source; unknown completeness; invalid latency and SLO values; duplicate/conflicting identities; unexpected source; wrong membership.
- Adjacent time windows with observations at start/end boundaries, missing timestamp, and separation of scenario IDs and cohort IDs.
- Deterministic JSON round trip, exact count preservation, no nonstandard JSON numeric values, stable fingerprint on repeated semantic input, changed fingerprint when evaluation-relevant inputs change.
- Forbidden/unknown dataset access is rejected before raw file open. Test without reading any reserved file.

### Property tests

Use a documented fixed seed and at least 1,000 deterministic bounded randomized cases across the following properties; it is not necessary to introduce a third-party property library.

- Order/permutation invariance of exact counts and decisions.
- Repartitioning identical observations among explicitly complete sources never changes exact ground truth.
- Additivity: combined K and N equal sums of disjoint component counts. Unequal source counts must be weighted by observation count (not average of source percentages).
- Latency threshold monotonicity: K cannot decrease as T increases; PASS cannot become BREACH when T rises, holding q and scope constant.
- Target monotonicity: PASS at a higher q implies PASS at lower q for the same scope and threshold.
- Positive unit conversion invariance; exact decision equality under rational reference computation.
- Reproduce a separate integer cross-product reference or independent simple enumeration; avoid testing only that the oracle agrees with its own helpers.

No coverage percentage alone constitutes a pass. Every named requirement needs at least one meaningful assertion, and failure/skip status must be explicit. Tests should fail loudly if an invariant is violated.

## 6. Deliverables

Use repository conventions; if starting from scratch, suggested structure:

    pyproject.toml
    src/histmergebench/{model.py,oracle.py,provenance.py,serialization.py}
    tests/{test_model.py,test_oracle.py,test_properties.py,test_provenance.py,test_serialization.py}
    fixtures/phase4a/  (small synthetic fixtures only)
    docs/phase4a/{ORACLE_SPEC.md,DATA_MODEL.md,LIMITATIONS.md}
    artifacts/phase4a/{VALIDATION_REPORT.md,TEST_LOG.txt,ENVIRONMENT.json,
                        VALIDATION_RESULTS.json,FILE_MANIFEST.json,FINAL_DECISION.md}

Deliver actual code, tests, fixture definitions, documentation, and the artifacts. FILE_MANIFEST.json should list relative paths, SHA-256 and byte sizes for included files; exclude itself, caches, environment folders, secrets, personal paths and third-party raw data. Generate it after artifact finalization.

Provide an independently runnable command (e.g. python -m unittest discover -s tests -v, or documented pytest command) and a small synthetic end-to-end example that creates model objects, evaluates contracts and writes deterministic JSON. Run commands and retain real exit codes; do not fabricate log output.

## 7. Acceptance gate and stop condition

Phase 4A can be recommended PASS only when all of these are demonstrated:

| Gate | Required evidence |
|---|---|
| G1 Exact ground truth | Inclusive boundaries, exact K/N and cross-multiplied decision; golden tests pass |
| G2 Input semantics | Unit/precision, identity, invalid inputs, provenance and temporal/file-order distinctions verified |
| G3 Incomplete data | Empty, unknown, incomplete, invalid and zero-request source semantics correctly distinguished |
| G4 Independent invariants | All mandatory tests plus >=1,000 seeded property cases pass; reference is independent |
| G5 Reproducibility | Repeatable synthetic outputs/fingerprints, commands, environment and SHA-256 manifest |
| G6 Holdout integrity | No reserved file read, no GenTD26 raw read, no final campaign; pre-I/O guard verified |
| G7 Scope adherence | No Phase 4B+ implementation, no scientific performance claims, limitations documented |

FAIL if any core gate is violated or tests fail. CONDITIONAL PASS only for nonessential follow-up with a precise limitation; skipped optional exploratory parity is not a core failure and must be marked SKIPPED. Never infer Mac validation just from cross-platform code; actual platform execution must be recorded. Codex's gate is a recommendation; ChatGPT will independently adjudicate it.

## 8. Return to ChatGPT

Stop after Phase 4A. Do not advance to Phase 4B. Return:

1. Repository path and concise implementation summary.
2. Architecture and key scientific semantics.
3. Actual commands, exit codes, number of tests, number of independent randomized cases, and failures/skips.
4. Golden case results with numerator/denominator, status and exact target.
5. Confirmation of holdout integrity and whether optional exploratory replay was skipped or executed.
6. Files created/modified and paths to artifacts.
7. Remaining limitations, deviations, and recommended PASS / CONDITIONAL PASS / FAIL with gate-by-gate reasons.

Attach or provide the contents of FINAL_DECISION.md, VALIDATION_REPORT.md, VALIDATION_RESULTS.json, FILE_MANIFEST.json, and core model/oracle tests/source for independent review. Do not include raw third-party data. Wait for approval before the next phase.

**Begin Phase 4A now.**
