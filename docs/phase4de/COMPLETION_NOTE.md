# Phase 4D–4E completion run

The first review archive and all prior checkpoint artifacts remain unchanged. The completion work fixes the unsupported-counter summary crash and uses a 12-minute resource sample spacing with one timestamp base per replicate. The resource runner now waits for a nonempty **live** block before creating a snapshot. Native arms also measure a bounded local-order query suite without changing ingested representation.

`run_phase4de_differential.py` generates 30 independent seeded synthetic cohorts with 2 or 8 sources. It uses the fixed Phase 4BC methods and layouts, exact raw oracle, five thresholds, q=.95/.99, zero and neighboring-boundary diagnostics. It records all supported and unsupported method rows, actual API status/annotations, source coverage, numerator/denominator, count conservation, point/decision discrepancy and near-target flags. No oracle truth is passed into a query expression.

`run_phase4de_migration.py` materializes the 14 predeclared scenario types with exact event IDs, cumulative native/classic histories, family and label switches, a counter reset, missing/duplicate telemetry, and 42 actual pre/during/post queries. Each record retains exact event-window oracle truth, telemetry ID coverage, instant and rate source coverage, actual query/status/annotations, numerator/denominator, short/long range diagnostics and sample schedule. A guard can withhold a numeric engine result. PromQL rate extrapolation is recorded separately from exact raw event counts.

Run **one command** from a normal Apple Silicon Mac Terminal:

```sh
cd "$HOME/HistMergeBench"
bash scripts/run_phase4de_completion.sh
```

The script requires Python 3.11 or newer as `python3.11` (or set `HMB_PYTHON`), `psutil==7.2.2`, native libsnappy, a working localhost bind, and the official Prometheus 3.17.0 Darwin arm64 release. If the release archive is absent, the script downloads it and verifies the published SHA-256 before extraction. It needs no sudo and no dataset files. It runs tests, original promtool and API cases, 30 cohorts, the 42-window migration matrix, nine resource arms × three fresh-store repetitions, then writes a completion report and verifies the review ZIP. A failed stage stops with its log and partial evidence retained under `artifacts/phase4de_completion/`; it does not create an empty completed-review ZIP.

The independent Linux findings in the completion prompt are evidence of Linux feasibility only. They are not Mac resource measurements. Phase 4F–4H and final experiments remain outside this run.
