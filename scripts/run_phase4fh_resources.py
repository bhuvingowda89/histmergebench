"""Future approved 90-run resource campaign with per-arm durable checkpoints."""

import argparse
import csv
import json
from pathlib import Path
import shutil
import time

from histmergebench.campaign import atomic_unit, authorize_execution, load_config, validate_unit
from histmergebench.model import ValidationError
from histmergebench.resource_fh import block_pair, final_workload
from histmergebench.resources import ARMS, run_arm

ROOT = Path(__file__).resolve().parents[1]


def _schedule(output, mode, seed):
    path = output / f"schedule_{mode}_{seed}.json"
    digest = final_workload(seed, mode)[2]
    if path.exists():
        data = json.loads(path.read_bytes())
        if data["input_sha256"] != digest or data["seed"] != seed or data["workload"] != mode:
            raise ValidationError("resource resume schedule changed")
        return data["base_timestamp_ms"]
    base_ms = (int(time.time()) // 60 * 60 - 6 * 3600) * 1000
    path.write_text(json.dumps({"seed": seed, "workload": mode, "input_sha256": digest,
                                "base_timestamp_ms": base_ms, "spacing_ms": 720000}, indent=2, sort_keys=True) + "\n")
    return base_ms


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prometheus", type=Path, required=True)
    parser.add_argument("--stores", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--approval", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    args = parser.parse_args()
    freeze_sha = (ROOT / "artifacts/phase4fh/FREEZE_MANIFEST.sha256").read_text().strip()
    authorize_execution(ROOT, ROOT / "artifacts/phase4fh/FREEZE_MANIFEST.json", freeze_sha,
                        args.approval, ("resource_campaign",), args.run_id)
    config, config_sha = load_config(ROOT / "configs/phase4fh/candidate_v1.json")
    args.output.mkdir(parents=True, exist_ok=True)
    all_runs = []
    timing_rows = []
    for mode in config["resource"]["workloads"]:
        for repeat, seed in enumerate(config["resource"]["final_seeds"]):
            base_ms = _schedule(args.output, mode, seed)
            order = ARMS[repeat % len(ARMS):] + ARMS[:repeat % len(ARMS)]
            for arm in order:
                unit = f"res:{seed}:{mode}:{arm}"
                unit_path = args.output / (unit.replace(":", "__") + ".json")
                if unit_path.exists():
                    payload = validate_unit(unit_path, config_sha, unit, args.run_id)["payload"]
                else:
                    run_id = f"rep{repeat}-{arm}"
                    store = args.stores / mode / str(seed) / run_id
                    try:
                        result, timings = run_arm(args.prometheus, store, arm, seed, run_id, base_ms,
                                                  workload_fn=lambda s, m=mode: final_workload(s, m),
                                                  workload_label=mode)
                        payload = {"status": "COMPLETE", "run": {"status": "PASS", **result}, "timings": timings}
                    except AssertionError:
                        raise
                    except (OSError, TimeoutError, ConnectionError, ValidationError) as exc:
                        partial = store / "accepted_batches.partial.json"
                        payload = {"status": "FAILED", "run": {"status": "FAILED", "run_id": run_id,
                                   "arm": arm, "seed": seed, "workload_label": mode,
                                   "reason": type(exc).__name__ + ": " + str(exc),
                                   "accepted_batches_before_failure": json.loads(partial.read_text()) if partial.is_file() else [],
                                   "retry_policy": "new approved run ID and output root"}, "timings": []}
                    atomic_unit(args.output, unit, payload, config_sha, args.run_id)
                    log = store / "server.log"
                    if log.is_file():
                        target = args.output / "server_logs" / mode / str(seed)
                        target.mkdir(parents=True, exist_ok=True)
                        shutil.copyfile(log, target / (run_id + ".log"))
                all_runs.append(payload["run"])
                timing_rows.extend({"workload": mode, **row} for row in payload["timings"])
                (args.output / "RESOURCE_RESULTS.partial.json").write_text(json.dumps({"runs": all_runs}, indent=2, sort_keys=True))
    checks = []
    for mode in config["resource"]["workloads"]:
        for seed in config["resource"]["final_seeds"]:
            group = {run["arm"]: run for run in all_runs if run["seed"] == seed and run["workload_label"] == mode}
            for arm in ARMS:
                if arm != "classic_aligned":
                    checks.append({"workload": mode, "seed": seed, "arm": arm,
                                   **block_pair(group[arm], group["classic_aligned"])})
    output = {"schema": "phase4fh.resource-results.v1", "runs": all_runs,
              "planned_runs": 90, "executed_runs": len(all_runs),
              "passed_runs": sum(r["status"] == "PASS" for r in all_runs),
              "block_pair_checks": checks,
              "block_byte_pairs_eligible": sum(c["eligible"] for c in checks),
              "block_byte_pairs_unavailable": sum(not c["eligible"] for c in checks),
              "snapshot_policy": "full retained logical snapshot bytes; no head/block/WAL double count",
              "statement": "descriptive matched smoke; no population cost ranking"}
    (args.output / "RESOURCE_RESULTS.json").write_text(json.dumps(output, indent=2, sort_keys=True) + "\n")
    with (args.output / "QUERY_TIMINGS.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=("workload", "run_id", "arm", "kind", "index", "milliseconds"))
        writer.writeheader()
        writer.writerows(timing_rows)
    print(json.dumps({key: output[key] for key in ("planned_runs", "executed_runs", "passed_runs", "block_byte_pairs_eligible")}, sort_keys=True))
    if len(all_runs) != 90 or output["passed_runs"] != 90:
        raise SystemExit("resource campaign incomplete; preserve failed units and logs")


if __name__ == "__main__":
    main()
