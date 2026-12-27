"""Future approved local measured-service trace, with no per-row latency export."""

import argparse
from decimal import Decimal
import json
from pathlib import Path
import tempfile
import threading
import time
from urllib.parse import urlencode
from urllib.request import urlopen

from histmergebench.benchmark import run_batch
from histmergebench.campaign import atomic_unit, authorize_execution, load_config, validate_unit
from histmergebench.model import Observation, Scope, SLOContract, SourceState, ValidationError
from histmergebench.secondary_service import REQUEST_KINDS, serve

ROOT = Path(__file__).resolve().parents[1]


def execute_seed(config, seed, request_count=None):
    if request_count is not None and (seed not in config["secondary"]["dev_seed_ids"] or request_count != 12):
        raise ValidationError("bounded request override is DEV only")
    count = config["secondary"]["requests_per_scenario"] if request_count is None else request_count
    unit = f"secondary:local:{seed}"
    scope = Scope("controlled-local-service", "cpu-sqlite", unit, "file_order",
                  (SourceState("A", "complete"), SourceState("B", "complete")),
                  config_id="phase4fh-secondary-v1")
    rows = []
    failures = []
    with tempfile.TemporaryDirectory(prefix="hmb-secondary-final-") as directory:
        server = serve(Path(directory) / "service.sqlite")
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            for index in range(count):
                kind = REQUEST_KINDS[0] if index % 4 < 3 else REQUEST_KINDS[1]
                request_id = f"{seed}:{index}"
                url = base + "/request?" + urlencode({"id": request_id, "kind": kind})
                start = time.perf_counter_ns()
                try:
                    with urlopen(url, timeout=10) as response:
                        body = json.loads(response.read())
                        if response.status != 200 or body["request_id"] != request_id or body["kind"] != kind:
                            raise ValidationError("local service response identity mismatch")
                    elapsed_ns = time.perf_counter_ns() - start
                    latency_ms = str(Decimal(elapsed_ns) / Decimal(1000000))
                    rows.append(Observation(scope.dataset_id, "synthetic", scope.scenario_id,
                                            scope.scope_id, request_id, "B" if index % 5 == 0 else "A",
                                            latency_ms, "ms", f"measured-local:{request_id}"))
                except Exception as exc:
                    failures.append({"ordinal": index, "reason": type(exc).__name__ + ": " + str(exc)})
        finally:
            server.shutdown()
            worker.join(timeout=10)
            server.server_close()
    contracts = tuple(SLOContract(f"local_t{threshold}ms_q{q}", str(threshold), "ms", q)
                      for threshold in config["secondary"]["threshold_ms"]
                      for q in config["secondary"]["targets"])
    if failures or len(rows) != count:
        return {"status": "FAILED", "role": "controlled_measured_local", "planned_requests": count,
                "successful_requests": len(rows), "failures": failures,
                "retry_policy": "new run ID and fresh output; no substitution",
                "cases": [{"case_id": f"{unit}:{contract.contract_id}", "status": "FAILED",
                           "reason": "LOCAL_REQUEST_FAILURE"} for contract in contracts]}
    evaluated = run_batch(((scope, tuple(rows)),), contracts)
    return {"status": "COMPLETE", "role": "controlled_measured_local", "planned_requests": count,
            "successful_requests": count, "failure_count": 0,
            "clock": "client time.perf_counter_ns including localhost HTTP",
            "cases": [{"case_id": f"{unit}:{case['contract_id']}", "status": "COMPLETE",
                       "oracle": case["oracle"].to_dict(),
                       "methods": [method.to_dict() for method in case["methods"]],
                       "alignment": "exact_edge" if Decimal(case["contract_id"].split("_t")[1].split("ms")[0]) == 10 else "fixed_classic_layout_interpolation",
                       "counter_200ms": "UNSUPPORTED_THRESHOLD"} for case in evaluated]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--approval", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    freeze_sha = (ROOT / "artifacts/phase4fh/FREEZE_MANIFEST.sha256").read_text().strip()
    authorize_execution(ROOT, ROOT / "artifacts/phase4fh/FREEZE_MANIFEST.json", freeze_sha,
                        args.approval, ("secondary_local",), args.run_id)
    config, config_sha = load_config(ROOT / "configs/phase4fh/candidate_v1.json")
    args.output.mkdir(parents=True, exist_ok=True)
    statuses = []
    for seed in config["secondary"]["final_seed_ids"]:
        unit = f"secondary:local:{seed}"
        path = args.output / (unit.replace(":", "__") + ".json")
        if path.exists():
            record = validate_unit(path, config_sha, unit, args.run_id)
            statuses.append(record["payload"]["status"])
            continue
        payload = execute_seed(config, seed)
        atomic_unit(args.output, unit, payload, config_sha, args.run_id)
        statuses.append(payload["status"])
    summary = {"schema": "phase4fh.secondary-results.v1", "status": "COMPLETE" if statuses == ["COMPLETE"] * 3 else "PARTIAL",
               "planned_scenarios": 3, "completed_scenarios": statuses.count("COMPLETE"),
               "per_row_latencies_exported": False,
               "domain": "controlled Mac local service, not independent external production trace"}
    (args.output / "SECONDARY_SUMMARY.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    print(json.dumps(summary, sort_keys=True))
    if summary["status"] != "COMPLETE":
        raise SystemExit("secondary local scenarios incomplete")


if __name__ == "__main__":
    main()
