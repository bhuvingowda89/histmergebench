"""Future approved 360-scenario factorial; never invoked during readiness."""

import argparse
import json
from pathlib import Path

from histmergebench.benchmark import run_batch
from histmergebench.campaign import (atomic_unit, authorize_execution, contracts, load_config,
                                     synthetic_unit, validate_unit)

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--approval", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    freeze_sha = (ROOT / "artifacts/phase4fh/FREEZE_MANIFEST.sha256").read_text().strip()
    authorize_execution(ROOT, ROOT / "artifacts/phase4fh/FREEZE_MANIFEST.json", freeze_sha,
                        args.approval, ("synthetic_factorial",), args.run_id)
    config, config_sha = load_config(ROOT / "configs/phase4fh/candidate_v1.json")
    args.output.mkdir(parents=True, exist_ok=True)
    units = []
    for sources in config["synthetic"]["source_counts"]:
        for allocation in config["synthetic"]["allocations"]:
            for regime in config["synthetic"]["regimes"]:
                for seed in config["synthetic"]["final_seeds"]:
                    unit = f"syn:{sources}:{allocation}:{regime}:{seed}"
                    path = args.output / (unit.replace(":", "__") + ".json")
                    if path.exists():
                        validate_unit(path, config_sha, unit, args.run_id)
                        units.append(path.name)
                        continue
                    scope, rows, input_sha = synthetic_unit(config, sources, allocation, regime, seed)
                    evaluated = run_batch(((scope, rows),), contracts())
                    payload = {"status": "COMPLETE", "role": "confirmatory_synthetic",
                               "input_sha256": input_sha, "observations": len(rows),
                               "cases": [{"case_id": f"{unit}:{case['contract_id']}", "status": "COMPLETE",
                                          "oracle": case["oracle"].to_dict(),
                                          "methods": [m.to_dict() for m in case["methods"]]} for case in evaluated]}
                    atomic_unit(args.output, unit, payload, config_sha, args.run_id)
                    units.append(path.name)
    if len(units) != 360:
        raise RuntimeError("synthetic final unit count incomplete")
    failed = sum(json.loads((args.output / name).read_bytes())["payload"]["status"] != "COMPLETE" for name in units)
    summary = {"status": "COMPLETE" if failed == 0 else "PARTIAL", "units": 360,
               "failed_units": failed, "contract_cases": 3600,
               "method_rows_max": 64800}
    (args.output / "SYNTHETIC_SUMMARY.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    print(json.dumps(summary, sort_keys=True))
    if failed:
        raise SystemExit("synthetic campaign has failed units; preserve explicit ledger")


if __name__ == "__main__":
    main()
