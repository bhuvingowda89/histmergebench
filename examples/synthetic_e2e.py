"""Build one synthetic scope from fixture and emit deterministic oracle JSON."""

import json
from pathlib import Path

from histmergebench import Observation, Scope, SLOContract, SourceState, evaluate_many
from histmergebench.serialization import canonical_json


def main():
    fixture = json.loads(Path("fixtures/phase4a/golden.json").read_text())
    rows = []
    for group in fixture["groups"]:
        for _ in range(group["count"]):
            i = len(rows)
            rows.append(Observation(fixture["dataset_id"], "synthetic", fixture["scenario_id"],
                                    fixture["scope_id"], str(i), group["source_id"],
                                    group["latency_text"], group["unit"], f"golden.json:group:{i}"))
    scope = Scope(fixture["dataset_id"], fixture["scenario_id"], fixture["scope_id"], "file_order",
                  (SourceState("A", "complete"), SourceState("B", "complete")), config_id="golden-v1")
    contracts = [SLOContract(f"golden-{i}", e["threshold_text"], e["unit"], e["target_text"])
                 for i, e in enumerate(fixture["expected"])]
    results = evaluate_many(scope, rows, contracts)
    for result, expected in zip(results, fixture["expected"]):
        assert (result.k, result.n, result.status) == (expected["k"], expected["n"], expected["status"])
    print(canonical_json([r.to_dict() for r in results]))


if __name__ == "__main__":
    main()
