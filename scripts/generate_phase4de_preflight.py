"""Record deterministic synthetic RW2 bytes and the exact planned query matrix."""

import hashlib
import json
from pathlib import Path

from histmergebench.benchmark import run_batch
from histmergebench.model import exploratory_grid
from histmergebench.remote_write import request_v2, snappy_block
from histmergebench.resources import ARMS, workload
from scripts.run_phase4de_engine import make_live_inputs, method_queries

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / "artifacts/phase4de"
FIXED_TIMESTAMP_MS = 1700000000000


def main():
    ART.mkdir(parents=True, exist_ok=True)
    series, scopes, timestamps = make_live_inputs(FIXED_TIMESTAMP_MS)
    encoded = request_v2(series)
    compressed = snappy_block(encoded)
    (ART / "SYNTHETIC_REQUEST.protobuf").write_bytes(encoded)
    (ART / "SYNTHETIC_REQUEST.snappy").write_bytes(compressed)
    scope, rows = scopes["fixed_matrix"]
    cases = run_batch(((scope, rows),), exploratory_grid())
    queries = []
    for case in cases:
        for method in case["methods"]:
            contract = next(c for c in exploratory_grid() if c.contract_id == case["contract_id"])
            plan = method_queries(method.method_id, contract.threshold_seconds)
            queries.append({"case_id": "fixed_matrix", "contract_id": contract.contract_id,
                            "threshold_seconds": {"numerator": contract.threshold_seconds.numerator,
                                                  "denominator": contract.threshold_seconds.denominator},
                            "target": {"numerator": contract.target.numerator, "denominator": contract.target.denominator},
                            "method_id": method.method_id, "queries": plan,
                            "expected_model_point": method.point,
                            "expected_model_status": method.point_decision,
                            "expected_oracle": case["oracle"].to_dict()})
    migration_queries = [
        "histogram_fraction(-Inf, 0.5, sum(hmb_mixed_latency))",
        "sum(histogram_count(hmb_mixed_latency))",
        "sum(histogram_fraction(-Inf, 0.5, hmb_mixed_latency) * histogram_count(hmb_mixed_latency)) / sum(histogram_count(hmb_mixed_latency))",
        "histogram_count(rate(hmb_switch_latency[2m]))",
        "histogram_fraction(-Inf, 0.5, rate(hmb_switch_latency[2m]))",
        "histogram_count(rate(hmb_switch_latency[3m]))",
        "sum(histogram_count(hmb_missing_latency))",
    ]
    (ART / "QUERY_PLAN.json").write_text(json.dumps({"version": "phase4de.v1", "fixed_matrix": queries,
                                                      "migration": migration_queries}, indent=2, sort_keys=True))
    values = {str(seed): workload(seed)[2] for seed in (42, 43, 44)}
    metadata = {"version": "phase4de.v1", "timestamp_ms": FIXED_TIMESTAMP_MS,
                "series": len(series), "histogram_samples": sum(len(s.histograms) for s in series),
                "float_samples": sum(len(s.samples) for s in series),
                "protobuf_bytes": len(encoded), "snappy_block_bytes": len(compressed),
                "protobuf_sha256": hashlib.sha256(encoded).hexdigest(),
                "snappy_sha256": hashlib.sha256(compressed).hexdigest(),
                "fixed_matrix_cases": len(cases), "planned_method_cases": len(queries),
                "migration_sample_times_ms": list(timestamps),
                "resource_arms": list(ARMS), "resource_replicate_input_sha256": values,
                "status": "SYNTHETIC_INPUTS_GENERATED_ONLY_NOT_INGESTED"}
    (ART / "SYNTHETIC_INPUTS.json").write_text(json.dumps(metadata, indent=2, sort_keys=True))
    print(json.dumps({"series": metadata["series"], "method_cases": len(queries),
                      "protobuf_bytes": len(encoded), "snappy_bytes": len(compressed)}, sort_keys=True))


if __name__ == "__main__":
    main()
