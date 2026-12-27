# Phase 4A exact oracle

For a complete nonempty scope, count `N` observations and `K` whose exact canonical latency in seconds is `<= T`. Parse finite nonnegative decimal text (including exponent notation) through `Decimal` and `Fraction`; binary floats are rejected. A target `q=a/b` passes exactly when `K*b >= N*a`. There is no tolerance, rounding or inferred request count.

`UNDEFINED_EMPTY` means the scope is attested complete and has zero requests (`K=N=0`, no ratio). `UNDEFINED_INCOMPLETE` means a required source is missing/incomplete or completeness was not attested (`K=N=null`, no ratio). Attestation must be a literal Boolean; only `True` authorizes completeness without a source manifest. Invalid rows raise `ValidationError`; they are never filtered. A complete zero-request source is valid. Observed-only counts are deliberately omitted for incomplete scopes.

The corrected exploratory configuration contains thresholds 100/150/175/200/300 ms and targets 0.95/0.99. It is a preset, not a limit on contracts. The oracle does not run PromQL or estimate from histograms.

Result JSON contains exact K/N, rational compliance, exact target and threshold, role and a semantic-input fingerprint. Deserialization validates count/rational/status consistency, including the target comparison. `verify_against(scope, rows, contract)` recomputes the result and fingerprint when trusted inputs are available; a hash-shaped string alone authenticates nothing.

Run from repository root: `PYTHONPATH=src /opt/homebrew/bin/python3.11 -m unittest discover -s tests -v`. End-to-end: `PYTHONPATH=src /opt/homebrew/bin/python3.11 examples/synthetic_e2e.py`. Pilot batch: `PYTHONPATH=src /opt/homebrew/bin/python3.11 examples/synthetic_batch.py`.
