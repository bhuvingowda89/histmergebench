# Phase 4F–4H consolidated validation

Plan: 26800 primary contract cases / 482400 maximum method rows; 360 factorial scenarios / 3600 cases / 64800 method rows; 84 migration realizations / 756 lookback cases; 90 resource runs; 3 controlled local-service scenarios / 30 contract cases. All are planned, not executed final outcomes.

Integrated tests: 51/51. DEV: 20 contract cases / 360 method rows after interrupted checkpoint/resume; nine W-matched temporal DEV windows planned. Approved 4D–4E smoke accounting checked 24 block-byte pairs and withheld 1 for unequal coverage. Local-service core calibration: 12 actual DEV requests, median 9.830167 ms; no final loopback trace. Exploratory Train-Ticket parity: SKIPPED. Power artifact is assumption-only.

Freeze: 62 exact source/config/docs/fixture/environment files, SHA-256 `7d4d43fdd7786ce73d3b087e25fca51da3543d61eff71a47d7d820ed2c62c0ea`; all previous review ZIP hashes match. No reserved raw access, GenTD26 access, final seed or Phase 5 run. Future planning estimate: 1–3 hours and 2–5 GiB scratch, uncertain.

| Gate | Decision | Evidence |
|---|---|---|
| F | PASS | Immutable plan, DEV ledger/resume, four RQ drivers/fixtures |
| G | PASS | Metadata-only eligibility, fallback, analysis fixtures and power sensitivity |
| H | PASS | Fail-closed pre-I/O guard, freeze hash, 51 tests, prior integrity |
