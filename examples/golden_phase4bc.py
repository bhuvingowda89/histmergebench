"""Emit Golden A/B observed results from small checked-in synthetic fixtures."""

import json
from fractions import Fraction
from pathlib import Path

from histmergebench import Observation, Scope, SLOContract, SourceState, evaluate
from histmergebench.decisions import evaluate_histogram_method
from histmergebench.histogram import encode_custom
from histmergebench.serialization import canonical_json


def make(case_name, data):
    sources = tuple(sorted({g[0] for g in data["groups"]}))
    scope = Scope("synthetic-phase4bc", case_name, "cohort-1", "file_order",
                  tuple(SourceState(s, "complete") for s in sources), config_id="golden-v1")
    rows = []
    for group_index, (source, value, count) in enumerate(data["groups"]):
        for local in range(count):
            i = len(rows)
            rows.append(Observation(scope.dataset_id, "synthetic", scope.scenario_id, scope.scope_id,
                                    str(i), source, value, "s", f"golden:{case_name}:{group_index}:{local}"))
    snapshots = tuple(encode_custom(scope, source, (r for r in rows if r.source_id == source),
                                    tuple(Fraction(x) for x in data[f"layout_{source.lower()}_seconds"]),
                                    f"synthetic-{source}") for source in sources)
    return scope, tuple(rows), snapshots


def main():
    fixture = json.loads(Path("fixtures/phase4bc/golden_cases.json").read_text())
    out = {"version": "phase4bc.v1"}
    a = fixture["golden_a"]
    scope, rows, snapshots = make("golden_a", a)
    out["golden_a"] = []
    for q in a["targets"]:
        contract = SLOContract(f"target-{q}", a["threshold_seconds"], "s", q)
        oracle = evaluate(scope, rows, contract)
        merge = evaluate_histogram_method(scope, snapshots, contract, "hetero_custom_merge", "merge", oracle)
        local = evaluate_histogram_method(scope, snapshots, contract, "hetero_custom_local", "local", oracle)
        out["golden_a"].append({"target": q, "oracle": oracle.to_dict(),
                                "merge": merge.to_dict(), "local": local.to_dict()})
    b = fixture["golden_b"]
    scope, rows, snapshots = make("golden_b", b)
    contract = SLOContract("target-0.95", b["threshold_seconds"], "s", b["target"])
    oracle = evaluate(scope, rows, contract)
    method = evaluate_histogram_method(scope, snapshots, contract, "custom_local", "local", oracle)
    out["golden_b"] = {"oracle": oracle.to_dict(), "method": method.to_dict()}
    print(canonical_json(out))


if __name__ == "__main__":
    main()
