# Paper 13 | HistMergeBench | Combined Phase 4B–4C implementation
Date: 2026-12-18
Decision: Phase 4A-R1 is approved to advance based on supplied validation evidence; direct review of corrected R1 source is deferred to this integrated checkpoint. Do not create another standalone Phase 4A cycle.

## Objective and scope
Implement the two phases together in the existing Mac project:
- 4B: Histogram representations, lossless/coarsening aggregation and estimators.
- 4C: SLO decision evaluation, count-only uncertainty and descriptive error/coverage metrics.

Deliver a working, validated synthetic end-to-end benchmark. This is bounded implementation, not scientific evaluation or a final campaign. Preserve the Phase 3E, 4A and 4A-R1 checkpoints and tests. Inspect AGENTS.md if present, existing modules and the Phase 3E validation artifacts; build on the corrected Phase 4A-R1 oracle and batch validator, not a replacement oracle.

### Constraints
- Python 3.11+, Mac-first and standard library where practical. Existing package conventions take precedence over suggested filenames.
- Use synthetic fixtures only during this combined phase. No real dataset downloads, no GenTD26 reading, no raw Train-Ticket 012–279 access, no final campaign. Optional 000–011 exploratory parity remains deferred; no need to obtain raw files for this implementation.
- No temporal rate/counter reset logic, full Prometheus integration, TSDB, resource profiling, manuscript, statistical inference, tuning or large-scale experiment. Phase 4D–4E covers engine/migration/resource work.
- Do not claim a new histogram algorithm, production-wide error rates, or operational resource savings. Bucket counts are descriptive proxies only.
- Do not expand Phase 4A requirements or refactor unrelated code; change interfaces only as required for the scientific functionality. Document nonblocking improvements instead of invoking additional cycles.

## 1. Representation and count preservation (4B)

### Shared snapshot model
Implement a validated snapshot for nonnegative finite latency observations, with dataset/scenario/cohort/config identity, source ID, histogram family and layout/schema, immutable per-bucket integer counts, total N, exact sum if recorded, and representation/provenance version. Use Phase 4A-R1 exact canonical seconds at the oracle boundary. Convert numeric representations explicitly for estimators. Validate monotonically ordered boundaries, nonnegative counts, total conservation, and source/scope identities. No NaN, infinity as a raw observation, negative counts or malformed layout. Define zero and +Inf overflow semantics. A complete zero-request source is valid; a missing source is not a zero-count source.

Raw request data may enter only the encoder and exact oracle. Histogram-only estimation and uncertainty routines must consume only the encoded counts/layout/metadata and query contract. Do not retain raw observations in an estimator object, use raw ranks to align/reconstruct unknown thresholds, or use the oracle to improve estimates. Keep the oracle available separately for scoring and independent testing.

### Custom explicit histogram
Implement disjoint counts for upper-inclusive intervals (lower, upper], plus a separate exact zero bucket (boundary 0) and terminal overflow. Support equivalent cumulative count view and round-trip validation. Use exact rational/decimal boundary identity for custom layouts. Default exploratory custom layouts (milliseconds), fixed before any future replay:
A = [0,10,25,50,75,100,150,200,300,450,600,1000,2000,5000,+Inf]
B = [0,10,25,50,75,125,150,250,300,450,750,1000,2000,5000,+Inf]
Store/interpret in seconds. Define boundaries and counts explicitly so exact edges, zeros and overflow are not double counted.

For compatible custom layout merge, sum counts. For heterogeneous custom native histogram merging (NHCB-style), retain only common finite boundaries (plus overflow), sum the cumulative counts at those common boundaries, and recover disjoint counts. Never invent counts at removed or noncommon boundaries. Correctly handle the case with only zero and +Inf retained. This is a model of native custom reconciliation, not a claim that arbitrary classic Prometheus sum-by-le is valid. Aligned classic cumulative exact queries are a distinct baseline.

### Standard exponential histogram
Implement schemas 1,2,3,4 initially; represent positive bucket indices with canonical upper boundaries 2^(i/2^s) seconds, inclusive upper bound and exclusive lower bound, plus an explicit zero bucket. Preserve sparse counts; no fabricated observations or clipping. Use finite positive inputs and a documented supported range; explicit validation error rather than silent overflow. Do not construct exponential buckets in milliseconds. Use a documented numerical boundary convention consistent with the pinned Prometheus source/replay for practical values. Test exact power-of-two boundaries and values immediately around both exact and nonexact powers; no uncorrected log-rounding assignment errors. If float edge compatibility differs from the raw exact oracle at extreme/representationally ambiguous edges, record the distinction and scope; do not silently redefine ground truth.

Mixed exponential resolutions merge by reducing to the coarsest schema; compute integer bucket mapping (ceil(i/2^(s_hi-s_lo)) for upper-inclusive positive index convention), count-conserving even for negative indices. Test downscaling with 1,2,3,4 and direct re-encoding equivalence on declared compatible fixtures. No approximate rebinning between explicit and exponential families. Direct mixed custom+exponential sum/merge is unavailable; emit explicit incompatibility/no-result, not zero. Local scalar estimate combination can handle both families individually if all required sources are complete and supported.

## 2. SLO estimation and uncertainty (4C)

Given fixed threshold T and target q, estimate fraction F=P(latency<=T) from each count-based representation. For complete nonempty histogram with total N:
- At a known boundary return exact cumulative K/N.
- Between finite adjacent custom boundaries l<T<u: use linear interpolation of the count mass in the containing bucket, with weight (T-l)/(u-l).
- Between positive finite standard exponential boundaries: logarithmic interpolation, w=log(T/l)/log(u/l). Zero bucket semantics must be explicit.
- For a terminal unbounded custom overflow containing T, do not invent a finite upper boundary or follow unverified engine behavior. If point estimate cannot be supported, return point UNAVAILABLE with explicit reason; count-only bounds remain available. Empty bin can be exact. Phase 4D will verify actual engine edge behavior. Positive underflow/overflow/unsupported exponential values likewise must not be silently excluded.
- Estimate-only floating arithmetic may use stable binary64/appropriate numeric methods and documented tolerance for comparisons with reference float results (absolute 1e-10 from Phase 3E). Exact oracle and count-only decision comparisons must not use tolerance. Point decision primary rule estimate >= exact q with explicit numeric comparison convention, separately record near-threshold flags/sensitivity rather than tuning a hidden epsilon. Numerical conformance tolerance is not an SLO policy.

### Count-only uncertainty
For each source, compute L_count and U_count: cumulative count through the greatest known lower boundary and cumulative count through the least known upper boundary bracketing T. At an exact boundary L=U=K; for an overflow use total count as the upper bound. Bounds represent identification from counts and inclusive edges, not sampling confidence intervals; do not use sum or raw ranks to claim tighter bounds. For complete known sources, aggregate counts and divide by total N (not unweighted mean):
  L = sum L_count / N; U = sum U_count / N; point = sum estimated_count / N
Use exact integer/rational bounds. Point should lie inside valid bounds (up to numerical tolerance); raw oracle fraction must be contained in bounds for complete valid encoding. For merge-first, derive bounds from the merged representation. For estimate-first, derive bounds per source and combine. For comparable valid representations, local count-bound width is <= merge-first width, although point accuracy need not strictly dominate. Never use posterior observations to shrink bounds.

### Decision policy
- Oracle: retain Phase 4A exact PASS/BREACH, UNDEFINED_EMPTY, UNDEFINED_INCOMPLETE and validation failure.
- Point: PASS iff estimated fraction >= q, BREACH otherwise, UNAVAILABLE if no valid estimate. No default PASS for missing/no result.
- Bound policy: PASS iff L>=q; BREACH iff U<q; INDETERMINATE otherwise. At U=q breach is not certified. If bounds unavailable due to incomplete scope or incompatible merge, mark UNAVAILABLE separately from INDETERMINATE. Complete empty scope is undefined, not a measured zero.
- Source-local: include each complete source's observation count, including valid zero-request sources (zero weight, not undefined contribution); never renormalize over partial/missing sources. If one required nonempty source lacks point estimate, combined point unavailable even when bounds valid. Distinguish invalid input failure from unavailable valid configuration and from unknown oracle.
- Keep source statuses, input/scope/contract/config identity, method ID, count, estimate, lower/upper, decision status/reason, and reference oracle in a versioned evaluation result. Use deterministic JSON, exact bound ratios, no NaN/Inf JSON values, schema clearly documented.

## 3. Predeclared baseline methods

Use identical raw observations, scope, source assignment, thresholds, oracle and expected sources across methods. Include at minimum these named method families:
1. Raw observation oracle (reference only, not deployable estimator).
2. Heterogeneous custom native merge-first and count-weighted source-local.
3. Uniform custom matched layout control; compare same-layout merge/local equivalence.
4. Uniform exponential schemas 1–4.
5. Mixed exponential schemas 3 and 1, merge-first and count-weighted source-local.
6. Bound-based certification corresponding to merge-first and local methods (output alongside point where meaningful).
7. SLO-aligned explicit/classic cumulative baseline: a single predetermined fixed union of all five exploratory threshold boundaries [100,150,175,200,300] ms added to a declared common layout BEFORE query evaluation. Do not change bucket layout per query or use holdout raw data to configure. Exact inclusive threshold counts expected for known grid.
8. Exact good-event/total-counter baseline for one predeclared threshold (use 200 ms for synthetic exploratory-grid validation only): deterministic count of observations <= that threshold collected during encoding; no histogram/interpolation. Other thresholds outside that fixed contract unsupported, explicitly recorded. This is distinct from an unrestricted raw oracle.
9. Mixed custom+exponential native merge-first unsupported diagnostic and count-weighted local scalar estimate where feasible (synthetic only; migration semantics later).

Use existing Phase 4A corrected threshold grid 100,150,175,200,300 ms; targets .95 and .99. Grid is configuration, not a limitation on arbitrary synthetic contracts. Preserve baseline metadata including representation family and configured resolution. Avoid labels claiming algorithmic novelty; local estimation and bounds are comparators.

## 4. Metrics and evaluation harness
For each case, produce paired oracle and method results from the same validated cohort. Integrate Phase 4A-R1 evaluate_batch or equivalent required nonoverlap validator before processing cohort batches; do not allow duplicated raw request provenance between disjoint cohorts. No aggregate performance claims from synthetic tests.

Implement deterministic descriptive summaries:
- M = number of matched cases with defined oracle. Keep total planned, invalid/failed cases, oracle-undefined, valid cases, decided, unavailable and indeterminate counts separately. No silently dropped cases. If M=0, rates null, not zero.
- False breach (#oracle PASS predicted BREACH / all oracle PASS cases), missed breach (#oracle BREACH predicted PASS / all oracle BREACH cases). Also decided-case conditional rates with clearly labeled denominators.
- Overall directional error/disagreement count for decided predictions, both fraction among defined oracle cases and among decided cases. Report coverage decided/M; unavailable and indeterminate separately. Do not credit undecided outputs as correct, or treat them as incorrect without explicit separately named metric.
- Point MAE in percentage points, signed bias in percentage points; denominator number of valid matched numeric estimates. Report bound width in percentage points, containment violations, and bound-policy decision coverage. Treat zero denominators as null, preserve counts.
- Log reason codes, per-scenario and per-contract grouping, method pair identities; preserve correlated cohort/contract/source identifiers for future statistics. No significance tests, pooling as independent samples, or inferred production prevalence.
- Count occupied bins and logical configured boundaries as structural descriptors only (not actual bytes, RAM, CPU or query costs).

## 5. Required bounded validation

Retain all existing Phase 4A-R1 tests and 1,200 randomized cases. Add focused independent assertions for the following. Do not chase perfect code coverage or noncritical refactoring.

### Golden A: Phase 3E conformance
Use the original synthetic mix in seconds: A=80×0.15,20×0.28; B=80×0.15,15×0.24,5×0.5. A custom edges [0,.2,.3,.4,+Inf]; B [0,.2,.25,.4,+Inf]. At T=.3:
- raw oracle 195/200=.975; target .95 PASS, .99 BREACH.
- custom merge-first common edges [0,.2,.4,+Inf], total 200, estimated compliance .8875, bounds [.80,.975]; .95 false breach and .99 correct breach.
- source-local count-weighted estimate .975, exact local bounds [.975,.975]; .95 PASS, .99 BREACH.
- aligned custom exact .975. Reproduce Phase 3E pinned fixture results, not the erroneous first exploratory exponential units.
- For merge-first bounds at .95 result INDETERMINATE; .99 certified BREACH. Local bounds at .95 certified PASS.

### Golden B: missed breach and abstention
Single complete synthetic source: 94 values at .15 s and 6 at .31 s; custom edges [0,.2,.4,+Inf]; T=.3, q=.95: truth .94 (BREACH); point .97 (PASS, missed breach); bounds [.94,1] (INDETERMINATE). Demonstrates both error directions are possible; no claim that local estimation is universally safe.

### Golden C: boundaries, missing/empty and weighting
Test exact equality at custom/exp boundaries and T=0; q=0,1; values on either side; overflow; zero-request source alongside nonempty source; missing/incomplete expected source and invalid histogram counts; heterogeneous source sizes must yield count-weighted—not average—fractions. Explicit mixed families merge unavailable, local fraction possible when complete. Include a nonaligned target at which exact-counter baseline is unavailable. Test summaries with false breach + missed breach + correct + indeterminate + unavailable + undefined oracle, independent denominator arithmetic and empty denominators.

### Property / differential tests
At least 500 seeded, bounded synthetic cases across relevant conditions (not hundreds of thousands of experiment observations):
- counts and sums preserved in encode/merge/downscale; direct encoding versus lossless coarsening where compatible.
- invariance to observation order and compatible merge association/order (point comparison tolerance documented); exact-bound count match.
- all valid count bounds contain independent raw K/N; no definite bound decision disagrees with known complete oracle; local width <= merge width when comparison supported.
- threshold monotonicity of cumulative counts and bounds; identical compatible layouts merge-first and local estimates agree within documented tolerance.
- different source assignments of same raw set retain oracle, not necessarily estimator outcomes; test unequal source counts.
- exponential downscale negative/positive index behavior, edge/zero/overflow handling, no incorrect units. Compare independent simple integer/boundary calculations; do not just assert an algorithm against itself.
- deterministic serialization, summary reproducibility and known roles/provenance checks. Ensure earlier R1 regressions still pass on integrated code.

### Actual engine scope
Prior Phase 3E real promtool v3.17.0 tests passed. This phase is Python implementation. If a local, already installed v3.17.0 promtool is available, optionally run the original fixed fixture and document version and exit code; do not acquire dependencies or delay this phase if unavailable. Full new adapter cross-conformance (including warnings/no-result and rate behavior) is mandatory in Phase 4D–4E, not an acceptance blocker here. Do not label simulator estimates as actual engine measurements.

## 6. Delivery and one consolidated checkpoint
Use existing architecture. Suggested modules: histogram.py, aggregate.py, estimators.py, decisions.py, metrics.py, benchmark.py and corresponding tests. Add a small synthetic end-to-end fixture/demo evaluating the complete baseline matrix and summaries, verify golden examples, repeat deterministic outputs. Include exact commands, exit codes, test counts, randomized cases/seed, expected vs observed golden metrics and known discrepancies. Document limitations/deferred Prometheus and real data steps.

Produce versioned artifacts under artifacts/phase4bc:
- FINAL_DECISION.md
- VALIDATION_REPORT.md
- VALIDATION_RESULTS.json (gates, golden and invariant evidence)
- TEST_LOG.txt, ENVIRONMENT.json
- SYNTHETIC_RESULTS.json or equivalent per-case and summary files
- FILE_MANIFEST.json for final included files (paths, bytes, SHA-256; exclude self and raw data)
- An implementation note describing histogram numeric semantics, baseline configurations, bound/point policy and metric denominators.

Create one HistMergeBench_Phase4BC_Review.zip containing the integrated package, tests (including Phase 4A-R1 corrections), synthetic fixtures, relevant docs and new validation artifacts/manifest. Preserve prior artifacts unchanged; include prior 4A-R1 manifest/report/test log and Phase3E checkpoint hash, not duplicate bulky ZIPs. Verify archive and complete manifest, no duplicates, unsafe paths, symlinks, caches, venvs, secrets or raw data.

### Scientific gate (consolidated)
Recommend PASS if:
1. Existing 4A-R1 regressions pass and validated batch pipeline is integrated.
2. Golden A–C exact results and core count/merge/downscale/bound invariants pass.
3. Both error directions and missing/indeterminate/undefined handling are correct; no raw oracle leakage into estimator, no false certified decision on valid complete fixtures, correct denominators.
4. End-to-end deterministic synthetic execution and archive verification succeed; no raw reserved data access or premature experiments.
Nonessential polish may be listed as deferred, not a blocker. If a genuine scientific correctness defect fails, report it with minimal reproducer and repair in this implementation pass; no unrelated refactor. State explicitly which tests were run or skipped. No claims of full real-engine or Mac resource validation.

Stop after combined 4B–4C. Return concise summary, new ZIP, reported gate results and any limitations. Next phase will be combined 4D–4E for actual Prometheus migration/resource harness. Do not advance automatically.

Begin now.
