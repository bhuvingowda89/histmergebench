# Paper 13 | HistMergeBench | Combined Phase 4D–4E implementation

Date: 2026-12-20
Decision: **Phase 4B–4C is accepted. Proceed directly to combined Phase 4D–4E.** No separate 4BC remediation phase.

## Mission and scope

Work in the existing Mac repository `/Users/nischithacn/HistMergeBench` (or its actual root). Implement and validate together:

- **4D: actual Prometheus engine integration and temporal migration correctness.**
- **4E: actual, matched-workload telemetry resource measurement harness.**

This is the last engine/measurement implementation checkpoint, not the final experiment. Phase 4F–4H will consolidate experimental drivers, dataset readiness, statistical/protocol checks and freeze. Do not begin those phases, the final campaign, or manuscript writing in this task.

Read repository AGENTS.md if present, Phase 4BC source/docs/tests, the Phase 3E decision and its existing promtool fixtures/resource smoke, and prior manifests. Reuse working code rather than rewrite it.

### Inputs and checkpoint policy

Required working inputs: the current source package, tests, fixtures, scripts, pyproject and Phase 4BC implementation/validation docs. Reference archive: `HistMergeBench_Phase3E_Validation.zip` (contains engine/migration fixtures, source manifest, replay and resource smoke evidence). Preserve original Phase 3E, 4A, 4A-R1 and 4BC review archives and any previously frozen artifacts that exist locally. Record their pre/post SHA-256 hashes; do not silently recreate missing historical files or modify prior results. If a historical archive is absent, use available pinned fixtures/evidence and record that absence. Do not stop solely because an old report is missing; stop only if an essential input to a gate cannot be obtained.

Independent 4BC review: 49/49 manifest entries verified; 28 tests passed directly on Linux, four Mac-specific provenance fixture tests passed with only the temp-directory adapted; all goldens identical; three signed-bias summary values differed by approximately 1e-15 across platforms. Prior R1 code/test hashes present in 4BC match the R1 manifest; pyproject was updated. Some old documentary files were not included, so old full archives must be checked on the Mac. No mathematical blocker was found. Portable temp-directory handling and cross-platform floating-point variation are nonblocking; do not undertake unrelated refactoring.

### Hard constraints

- Mac-first, actual native Prometheus 3.17.0 (pinned Phase 3E revision 09044a3c117f4690a75518ae0ef591a9c7181939), Python 3.11+; lightweight explicit dependencies allowed. Use synthetic fixtures only.
- No raw Train-Ticket files 012–279, GenTD26 data, final dataset download, large campaign or holdout tuning. Even 000–011 exploratory replay is optional and not required here; do not open it for this task.
- Never change the exact Phase 4A-R1 raw-request oracle to imitate floating-point histograms or PromQL. Keep count-only bounds conditional on valid complete encoding; distinguish model truth from real-engine estimates. Preserve fixed method definitions from 4BC.
- No fabricated measurements, substitute-engine results, zero for missing output, per-query retuning, or claims of performance superiority based on smoke tests. Record failures, warnings, numeric discrepancies, coverage and provenance honestly.
- Proceed through both phases in one task. Fix actual blocking defects within the task as needed; document minor limitations without creating a new standalone remediation cycle.

## 1. Phase 4D: real engine adapter and conformance

### 1.1 Actual executable and reproducible configuration

Obtain the official pinned release for the host architecture (Darwin arm64 on Apple Silicon, Darwin amd64 if Intel). Verify the published archive SHA-256; retain URL, expected/actual hashes, executable hashes, version/revision, machine, OS, Python, dependency versions, flags, config and run commands as evidence. Do not move to another release silently. If the binary already exists, verify its provenance/version. Install only needed local dependencies; use a fresh temporary TSDB and bind receiver/query interfaces to 127.0.0.1 on unused ports. Start/stop process robustly, readiness timeout, query timeout and cleanup. No external service/account required. If official binaries cannot be installed/run, report BLOCKED for real-engine work, not simulator PASS.

Use actual promtool tests and actual live Prometheus HTTP API execution; these have complementary roles. Retain the original pinned fixtures unchanged or copy them with explicit source hashes:

- Phase 3E `promtool_conformance_v3_17_0.yml`: six assertions.
- Phase 3E corrected `migration_conformance.yml`: six assertions (not the falsified initial fixture).

Capture actual exit codes, stdout/stderr and version. Golden A 195/200 = 0.975 raw, NHCB merge 0.8875, source-local 0.975, aligned 0.975 at 300 ms; q=0.95 classification reversal. These are the original dedicated golden layouts, not a reason to alter the default Phase 4BC layouts. Golden B 94/100 raw, point 0.97 PASS at q=.95, count-only interval [.94,1] INDETERMINATE; use its real fixture/representation and verify applicable engine point estimate.

### 1.2 Differential conformance from synthetic counts

Generate small deterministic fixtures from the Phase 4BC encoders and independent raw-count expectations. Exercise the supported fixed baseline matrix:

- homogeneous and heterogeneous custom native histograms (NHCB), compatible intersection/coarsening; source-local versus merge-first;
- uniform exponential schemas 1–4; heterogeneous 3/1 resolution; sparse and negative indices; zero handling; exact and neighboring boundaries;
- aligned classic cumulative buckets and predeclared exact good-event/total 200 ms counter (not supported at other thresholds);
- direct mixed custom/exponential merge (no series), valid source-local scalar combination, empty and missing sources;
- agreed threshold grid 100/150/175/200/300 ms with q=.95/.99; additional boundary-focused synthetic inputs clearly marked diagnostic.

Use appropriate PromQL expressions; get per-source counts, numerator/denominator/estimates and returned series identity/cardinality separately. Query the applicable estimators using the encoded histogram or scalar counters only; do not pass oracle truth into their implementation. Pair raw oracle for scoring afterward. At minimum run the original two golden cases, the fixed 4BC synthetic matrix and a separate bounded seeded differential set (e.g., 30–50 cohorts with distinct distributions and 2/8 sources). Run at least the golden and migration/coverage cases through the actual server, not just promtool. Retain generated inputs and exact query expressions/expected values, outputs and case ledger.

For ordinary supported, unambiguous finite inputs, require absolute point-value difference <= 1e-10 and exact known count conservation. Compare actual decision from engine result against the model, and separately against raw truth. Record signed discrepancy, max absolute difference, count of tested pairs, mismatch classes and near-target sensitivity. Do not use epsilon to relabel SLO PASS or BREACH; use the applicable contract, and record if floating-point effects cause a decision flip near target. Do not make comparisons of NaN or missing results as numeric zeros.

**Boundary discipline:** the raw oracle uses exact canonical seconds and inclusive <=; Prometheus works with binary64. Test actual input serialization, exact powers of two, just below/above boundaries, zero and a custom overflow. Record representational ambiguity, engine interpolation behavior (including overflow), actual native index/span/delta conventions, any zero-threshold handling and unsupported inputs explicitly. Do not assert exact boundary identity across libm implementations. A supported unambiguous discrepancy that would change the research result is a blocking defect unless correctly explained and model/adapter scope repaired with regression tests. A documented unsupported boundary/overflow domain is acceptable if the campaign excludes it explicitly or correctly records unavailable. Keep raw truth unchanged. Bounds calculated from simulator counts must not be represented as proven bounds for a differently rounded, reset-adjusted or incomplete engine histogram.

### 1.3 Query contract / missing-result API

Create an engine result adapter that retains:
- engine version, case/method/query ID, source and window identity, threshold and SLO target, expected and returned source counts, metric/label cardinality, denominator and numerator where applicable;
- raw HTTP response status, Prometheus status/resultType/data, warnings and infos (preserve exact returned text), numeric finite value if valid, explicit no-series/NaN/Inf/unsupported/timeout/error/unavailable/empty status and reason; raw response log or stable reference;
- separately: oracle truth/status, point decision, bound decision if scientifically valid, near-target flag.

Multi-source scalar combination must validate membership and completeness before returning a decision. The expected source list comes from the synthetic workload configuration/coverage ledger, not just surviving series. A source with zero requests and valid observation is not an absent series. Do not let PromQL implicitly drop a missing source when normalizing a result. Missing observation and intentional migration overlap/duplication have explicit reasons. No-result, incomplete coverage, oracle-undefined, and bound-policy INDETERMINATE remain distinct. Negative API/timeout/partial/multi-series cases can use deterministic adapter tests in addition to real server fixtures. Capture warnings/infos from actual API responses without hard-coding fictional or version-dependent strings; promtool expression assertions alone do not establish warning capture.

## 2. Phase 4D: temporal migration and cumulative-rate scenarios

Define deterministic synthetic event streams with exact request/event IDs, latency, source and timestamps; independent ground truth per planned window, no access to raw observations by point estimators. Build cumulative histogram snapshots/counters across sample times. The workload oracle and actual observed telemetry coverage are separate: a complete generated workload with missing telemetry can have defined oracle truth but an unavailable method result.

Separate:
1. instantaneous snapshot/histogram aggregation;
2. cumulative counter deltas and Prometheus rate-window estimators.

The Phase 4A oracle uses half-open windows [start,end); PromQL range selection uses (t-W,t]. Explicitly align windows (or use events strictly inside) for matched fixtures; add a boundary test and show which events/samples are included. Rate extrapolation, sample positions, counter resets and interval coverage can make PromQL rates differ from exact window counts. Do not infer exact raw counts from an extrapolated rate; only assert numerical equality when the controlled fixture supports it. For each window, record start/end, samples per series, expected events, telemetry state, engine denominator/rate, exact oracle count, estimates/decisions and flags. Use separate diagnostics for rate vs snapshot units.

Implement a compact, predeclared migration matrix with stable-before/stable-after controls and staggered transition time; at least these scenario types:
- compatible custom layout reconciliation with removed boundaries;
- exponential resolution downscale/upscale across sources and over time;
- simultaneous mixed custom/exponential, including valid source-local query and unavailable merge;
- same-label cross-family switch, reset, and switch-back inside a window;
- new-label migration with deliberate duplicate coverage and deliberate missing coverage; distinguish disjoint source partitions from overlapping identity; reject duplicate/unknown coverage, do not silently sum;
- classic/native coexistence as separate compatible query families; no unjustified arithmetic over mismatched representations;
- missing source, insufficient samples, complete-empty case and ordinary counter reset; short and long query windows straddling rollout.

Reproduce Phase 3E facts: simultaneous mixed direct sum no series; scalar count 200 and local fraction .85; same-series custom->exp two-sample rate yields count rate 100/60 and fraction .9; custom->exp->custom three-sample rate no series. These are pinned fixture facts, not universal migration rules. Document warning/annotation behavior observed from live API, including when none is returned. At least one real API case must exercise each of: compatible merge, mixed-family no-result, reset/switch temporal query, missing-source guard, duplicate coverage guard, and stable exact baseline. If duplicate detection is harness-side, say so; engine cannot infer workload identity purely from labels. No truth hidden by dropping bad windows. Summarize pre/during/post planned windows, true PASS/BREACH, false/missed breach, unavailable/indeterminate/coverage, exposure windows/duration with defined duration and without claiming a real outage.

## 3. Phase 4E: matched actual resource harness

### 3.1 Workload and representations

Extend Phase 3E real server smoke rather than replacing it with structural bucket-count proxies. Use identical seeded nonnegative synthetic events, source identities, sample schedule, total observations, time span, query thresholds and contract across compared arms. Default small smoke: 16 sources x 24 cumulative sample frames x 64 new observations/source/frame, seed 42 plus deterministic independent replicate seeds. Use at least 3 independent fresh process/store repetitions per arm and deterministic rotated/randomized arm order. Modest scale only, no production claims. Retain enough data for exact per-arm input identity/checksum and count verification (synthetic inputs may be regenerated by seed). Log sample spacing and lookback/rate configuration. A separate small timestamp-spaced/compaction workload is allowed if needed, identical across arms.

Resource arms: fixed aligned classic baseline; fixed heterogeneous custom-native NHCB baseline and a uniform custom control if practical; uniform exponential schema 1, 2, 3, 4; mixed exp 3/1 as supported; predetermined 200 ms good/total counter as limited-flexibility comparator. Distinguish same ingested representation with merge versus local query ordering (not separate storage savings). Measure actual custom-native ingestion; use protocol that supports custom_values (e.g. Remote Write 2.0, verify against pinned definitions/server). Use the same protocol, Snappy implementation and request batching across arms where possible. If an implementation constraint genuinely requires different protocol, identify the comparison as protocol-confounded, record separate matched groups; do not present as directly comparable bytes. No handwaving wire cost from bucket counts. Keep raw data event generation/encoding overhead separate from collector/server memory/CPU.

### 3.2 Actual collection

Use real compressed protobuf remote-write request bodies and actual server acceptance; verify label/schema/sample counts/queryable cumulative totals and planned/accepted/rejected requests. Record request body bytes before compression and after Snappy (excluding HTTP transfer headers; not total network bytes), request batching and sample type/cardinality. If using RW2, validate required response header counts and errors; retain receiver logs. Confirm correct native spans/deltas and NHCB values. Exact counter should be correct only at its fixed 200 ms target and valid coverage; aligned classic exact numerator/count baseline only at configured thresholds.

Within each fresh store/run, record:
- total observations, sample frames, actual ingested time series and samples (classic buckets, sum/count, native histogram samples, counters), compressed/uncompressed payload bytes, elapsed encoding/ingestion wall time;
- actual TSDB logical file sizes for snapshots/head and compacted blocks separately, WAL/checkpoints/head files separately where available, recording inclusion/exclusion and sampling time. Do not count a live snapshot copy twice or confuse logical file sizes with disk allocation. Demonstrate genuine nonempty compaction/block generation on a matched small workload using supported pinned server config and sufficient time span; verify block metadata and record coverage/time span. Head snapshot is not compacted-block evidence. If compaction cannot be generated, preserve head measurement and mark compacted-TSDB part incomplete, not measured;
- actual process RSS (baseline, post-ingest and measured peak with sampling policy), server user/system CPU deltas during ingestion and query windows where available, client/query wall time, process scope and OS tooling. Do not report loopback latency as engine-only time or process CPU as precise per-query CPU;
- fixed query suite with identical query workload and comparable semantics; separately document method-specific queries. Record individual latency measurements, number of warmups, warm p50/p95, first-query-after-fresh-process/open measurement (not guaranteed OS-cache-cold), actual query count, errors and query output cardinality. Suggested 5 warmups + 30 timed repeats for primary comparable query per arm, plus bounded merge/local queries; avoid excessive Mac runs. If measuring true cold cache is impractical, label the cold approximation accurately.

Control fresh stores, server flags/retention, timestamps, warmup and query schedule, concurrency (serial unless declared), arm execution order, load and resource collection overhead. Log hardware, architecture, RAM, OS, binary, dependencies, protocol, flags, seed and run ID. Verify count conservation, ingestion success and expected query coverage first. Record failed/partial runs and retry decisions, not silently omit them. Resource observations are descriptive smoke evidence only; 3 repetitions establish harness usability, not a powered benchmark or confidence in rankings. No cost claims from proxy bucket counts or single-run Phase 3E Linux measurements.

## 4. Integrated testing and reproducible outputs

Keep Phase 4A-R1 and Phase 4BC code paths and all 32 tests passing, including 1,700 seeded cases. Add bounded unit/integration tests for engine response parsing/status, missing and duplicate coverage, temporal boundaries, rate vs raw units, resets, actual conformance, resource manifest and validation/accounting. Unit tests may mock network responses only for parser/negative paths; core real-engine gates must execute real binaries. Mark optional infeasible environments explicitly, do not count skipped actual tests as passed. Existing platform-specific test fixture can be adapted via a portable runner without altering historical archive or provenance logic. Pin dependencies and give exact Mac commands for tests and smoke.

Keep deterministic workload, query plan and mathematical result artifacts, and compare repeated deterministic sections (ignore measured timestamps, runtime IDs, paths, timing/RSS/CPU only via documented schema, not indiscriminately). Actual durations/resource measurements need not be byte-identical. Validate all ledgers and denominators; archive expected vs actual counts, points, mismatches, warnings, statuses, and completeness. No silently ignored failures.

## 5. Consolidated acceptance gates

G1 Actual engine: pinned Mac Prometheus/promtool provenance, original conformance + corrected migration fixtures pass, new cross-conformance passes for supported cases with explicit tolerance, live API goldens, discrepancy ledger and correct missing statuses.

G2 Temporal validity: stable/migration scenarios, coverage and duplicate guard, independent oracle and rate-window semantics, real API warnings/infos/no-series captured, planned window ledger complete. All scientific correctness assertions pass; distinguish unexplained mismatches from valid engine behavior.

G3 Actual resource feasibility: successful matched repeated runs, real compressed-wire/TSDB/head/compacted-block/CPU/RSS/query observations with controls and raw logs, verified count preservation and measured values rather than proxies. Clearly distinguish unavailable instrumentation from actual measurements. Failure to measure a required resource dimension is partial/blocking for that part, never a fabricated PASS; isolated noncritical instrumentation caveats do not invalidate correct 4D.

G4 Integrated regression and reproducibility: original + new tests and deterministic mathematical outputs pass; sources and prior archives unchanged except authorized new implementation changes; complete manifest/audit; no restricted raw data use.

One final decision: PASS for combined 4D–4E if all required gates pass; otherwise PARTIAL/BLOCKED with exact downstream consequence and the narrowest fix. Do not initiate another phase merely to polish documentation. If a noncritical limitation remains, describe it and carry to Phase 4F–4H. Never mark final experiments approved at this checkpoint.

## 6. Deliverables

Use package conventions; suggested new modules engine, migration, resources, scripts and synthetic test fixtures. Keep docs and artifacts separate from earlier checkpoint outputs.

Create `docs/phase4de/IMPLEMENTATION_NOTE.md` and `LIMITATIONS.md` and `artifacts/phase4de/`:
- FINAL_DECISION.md, VALIDATION_REPORT.md, VALIDATION_RESULTS.json, TEST_LOG.txt
- ENVIRONMENT.json (executable/archive provenance, dependencies, hardware/config/commands)
- ENGINE_CONFORMANCE.json and real promtool/API logs with query/case mapping and discrepancy ledger
- MIGRATION_RESULTS.json (full per-window ledger and summaries)
- RESOURCE_RESULTS.json (per-arm/per-repetition actual measurements, counts, workload/order/control metadata and measurement definitions); query timing CSV/JSON and server logs
- CHECKPOINT_INTEGRITY.json (before/after prior archive hashes if locally available; indicate unavailable)
- FILE_MANIFEST.json (relative path, SHA-256, byte size; exclude self, old ZIPs, binaries, TSDB stores, dependencies, caches, raw third-party data)

Include code, tests, new synthetic fixtures, runnable commands and artifacts in `HistMergeBench_Phase4DE_Review.zip`. Verify every manifest-listed entry on disk and within the archive, check archive paths and reproducibility. Do not embed large binary executables/database directories or prior ZIPs. Print exact commands, result counts, numeric maxima, observed migration outcomes, arm/repetition counts and the measured resource dimensions; report all four gate decisions and any blockers in the final Codex summary. Preserve the prior checkpoint artifacts; do not run final or reserved data experiments.

Stop after the combined 4D–4E report/ZIP. Next is combined Phase 4F–4H experimental readiness and protocol freeze, subject to this result.
