"""Run all 9 matched resource arms x 3 fresh-store replicates with verified binary."""

import argparse
import csv
import json
from pathlib import Path
import shutil

from histmergebench.resources import run_repetitions

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prometheus", type=Path, required=True)
    parser.add_argument("--stores", type=Path, default=Path("/private/tmp/hmb-phase4de-resource-stores"))
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/phase4de")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    result, timings = run_repetitions(args.prometheus, args.stores)
    (args.output / "RESOURCE_RESULTS.json").write_text(json.dumps(result, indent=2, sort_keys=True))
    with (args.output / "QUERY_TIMINGS.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=("run_id", "arm", "kind", "index", "milliseconds"))
        writer.writeheader()
        writer.writerows(timings)
    logs = args.output / "server_logs"
    logs.mkdir(exist_ok=True)
    for run in result["runs"]:
        source = args.stores / run["run_id"] / "server.log"
        if source.is_file():
            shutil.copyfile(source, logs / (run["run_id"] + ".log"))
    summary = {"runs": len(result["runs"]), "passed": sum(r["status"] == "PASS" for r in result["runs"]),
               "failed": result["failed_runs"], "timing_rows": len(timings)}
    print(json.dumps(summary, sort_keys=True))
    if result["failed_runs"]:
        raise SystemExit("resource repetitions incomplete; see RESOURCE_RESULTS.json")


if __name__ == "__main__":
    main()
