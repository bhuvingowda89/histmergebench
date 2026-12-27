"""Fixed synthetic baseline matrix and descriptive summaries; no real data."""

import json
from pathlib import Path

from histmergebench import Observation, Scope, SourceState
from histmergebench.benchmark import cases_to_dict, run_batch
from histmergebench.metrics import summarize
from histmergebench.model import exploratory_grid
from histmergebench.serialization import canonical_json


def main():
    fixture = json.loads(Path("fixtures/phase4a/golden.json").read_text())
    scope = Scope(fixture["dataset_id"], fixture["scenario_id"], fixture["scope_id"], "file_order",
                  (SourceState("A", "complete"), SourceState("B", "complete")), config_id="phase4bc-fixed-v1")
    rows = []
    for group_id, group in enumerate(fixture["groups"]):
        for local in range(group["count"]):
            index = len(rows)
            rows.append(Observation(scope.dataset_id, "synthetic", scope.scenario_id, scope.scope_id,
                                    f"request-{index}", group["source_id"], group["latency_text"],
                                    group["unit"], f"golden.json:group-{group_id}:row-{local}"))
    cases = run_batch(((scope, tuple(rows)),), exploratory_grid())
    output = {"version": "phase4bc.v1", "fixture": "fixtures/phase4a/golden.json",
              "cases": cases_to_dict(cases), "summary": summarize(cases)}
    print(canonical_json(output))


if __name__ == "__main__":
    main()
