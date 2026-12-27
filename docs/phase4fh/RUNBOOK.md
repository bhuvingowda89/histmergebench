# Phase 4F–4H readiness and future handoff

Run the bounded readiness workflow from the repository root:

```sh
bash scripts/run_phase4fh_readiness.sh
```

It validates the 280-entry pinned metadata manifest without opening reserved content, generates the 31,276-case plan, runs only two disjoint synthetic DEV units, checks interruption/resume and analysis, performs a 12-request local-core calibration, evaluates the approved 4D–4E smoke accounting, runs original and new regressions, and verifies a sorted SHA-256 freeze manifest. It does not fetch raw third-party data, run final seeds or create an approval. `PYTHONPATH=src:. python3.11 scripts/phase4fh.py validate` verifies the frozen bytes after packaging; any change requires a new reviewed candidate.

The candidate freeze is **not execution permission**. After independent review, a separate explicit Phase 5 approval must bind `freeze_sha256`, `run_id`, and exact `dataset_ids` in a JSON file with schema `phase5.execution-approval.v1`. Five separate approved files are expected for the future one-command driver: `primary.json` with exactly IDs 012–279, and `synthetic.json`, `temporal.json`, `resource.json`, `secondary.json` with scope IDs `synthetic_factorial`, `temporal_migration`, `resource_campaign`, `secondary_local`, respectively. The current checkpoint creates none of these files or tokens. The guard verifies the full freeze before any reserved file path/open/download and before any final seed. A changed code/config/metadata byte or mismatched run/ID fails closed. This is a research workflow guard, not an OS security boundary.

Only after that separate approval, the future single command is:

```sh
bash scripts/run_phase4fh_after_approval.sh APPROVED_RUN_ID /absolute/approval-directory /absolute/fresh-output-root
```

The future driver uses pinned Prometheus 3.17.0 revision `09044a3c117f4690a75518ae0ef591a9c7181939`; the executable must be prepared using the existing checksum-verifying 4D–4E script. Primary raw files are fetched one pinned blob at a time in memory after approval (or an explicit canonical local input root can be passed to `phase4fh.py execute`), checked against byte length and Git blob SHA-1 before CSV parsing, never cloned wholesale. Each cohort/scenario unit commits atomically with a config hash and run ID; resume validates committed records. Failed units remain visible and need a new approved run ID/output root for retry. Final statistical analysis requires a completed run manifest with per-unit hashes. The command above is documented for future approval and was **not run** in Phase 4F–4H.

The Phase 5 driver writes the same hash-bound expected-unit list for all five domains before starting a domain. It records `DOMAIN_CONTEXT.json`, each domain's `EXPECTED_UNITS.json` and `DOMAIN_LEDGER.json`, and `DOMAIN_STATUS.json`; unstarted units remain explicit. A domain with accounted failed units can be followed by an independently approved domain. A malformed checkpoint, missing unit after a subprocess exits, or correctness assertion stops the driver. Primary analysis accepts a fully accounted `ACCOUNTED_WITH_MISSING` manifest and reports the absent-file worst/best envelope. A primary unit's integrity receipt is inside its one atomic JSON commit, so interruption cannot split a unit from its receipt. The bounded primary acquisition policy is two retries after the first attempt for transient transport errors only; pinned identity and CSV schema errors have no retry. A committed failed unit is never overwritten.

The DEV timings are local implementation measurements, not full-campaign performance. Two synthetic 400-observation units took about 0.6–0.7 seconds each with tracing enabled and produced roughly 244–372 KiB per unit; extrapolating 2,680 primary units plus 360 factorial units suggests roughly 35–90 minutes of model processing and approximately 0.6–1.5 GiB of aggregate unit JSON. The 27 approved Mac resource smoke runs finished within the earlier short checkpoint; 90 runs plausibly need several minutes plus compaction variance. Budget **1–3 hours and 2–5 GiB scratch** for the full future run including transfer, TSDB/logs and analysis, with substantial uncertainty. Live DEV probes in the Phase 5 preflight sandbox could not bind localhost, so these figures are not refreshed live measurements or guarantees. These estimates do not justify a cost ranking.
