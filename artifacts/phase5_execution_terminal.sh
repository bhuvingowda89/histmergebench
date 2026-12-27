#!/usr/bin/env bash
# Terminal launcher for the already authorized Phase 5 run. Kept outside the frozen manifest.
set -euo pipefail
cd /Users/nischithacn/HistMergeBench
export HMB_PYTHON=/opt/homebrew/bin/python3.11
export PYTHONPATH="$(pwd -P)/src:$(pwd -P)"
export RUN_ID=phase5-final-v1
export APPROVAL_DIR="$(pwd -P)/artifacts/phase5_approvals/$RUN_ID"
export OUTPUT_ROOT="$(pwd -P)/artifacts/phase5_runs/$RUN_ID"

"$HMB_PYTHON" - <<'PY'
import hashlib, json, os, shutil, subprocess, tempfile, time
from pathlib import Path
from histmergebench.campaign import load_config
from histmergebench.engine import PrometheusServer
from histmergebench.temporal_fh import realization
from scripts.phase4fh import validate
from scripts.run_phase4fh_temporal import execute_one
from scripts.run_phase4fh_secondary import execute_seed
from scripts.preflight_phase5 import SCOPES, preflight

root = Path.cwd().resolve()
approved = "8678ce75832efa46b4a8eb706b3bfa9499bf148c335ed1f57e681e34b614a134"
run_id = os.environ["RUN_ID"]
approval_dir = Path(os.environ["APPROVAL_DIR"])
out = Path(os.environ["OUTPUT_ROOT"])
stores = Path("/private/tmp") / ("hmb-fh-stores-" + run_id)
assert run_id == "phase5-final-v1"
assert all(not p.exists() and not p.is_symlink() for p in (approval_dir, out, stores)), "Existing run or approvals: use documented resume, do not overwrite"
manifest = root / "artifacts/phase4fh/FREEZE_MANIFEST.json"
assert hashlib.sha256(manifest.read_bytes()).hexdigest() == approved
assert (manifest.parent / "FREEZE_MANIFEST.sha256").read_text().strip() == approved
assert validate(freeze=True)["validated_cases"] == 31276
exe = Path("/private/tmp/hmb-prometheus-3.17.0-darwin-arm64/prometheus")
env = json.loads((root / "artifacts/phase4de_completion/ENVIRONMENT.json").read_bytes())
assert exe.is_file() and os.access(exe, os.X_OK), "Pinned Prometheus not prepared; use existing checksum-verifying preparation script"
assert hashlib.sha256(exe.read_bytes()).hexdigest() == env["executables"]["prometheus"]["sha256"]
version = subprocess.check_output([str(exe), "--version"], stderr=subprocess.STDOUT, text=True)
assert "3.17.0" in version and "09044a3c117f4690a75518ae0ef591a9c7181939" in version
assert shutil.disk_usage(root).free >= 5 * 1024**3, "Allow at least 5 GiB free scratch; more is preferable"
config, _ = load_config(root/"configs/phase4fh/candidate_v1.json")

# Only disjoint DEV seeds here. These checks precede all actual approval tokens.
local = execute_seed(config, 950001, request_count=12)
assert local["status"] == "COMPLETE" and local["successful_requests"] == 12
plan = realization(config, "stable_after", 930001, 2)
with tempfile.TemporaryDirectory(prefix="hmb-p5-mac-dev-", dir="/private/tmp") as tmp:
    with PrometheusServer(exe, Path(tmp)/"store") as server:
        temporal = execute_one(server, config, plan, (int(time.time())-480)*1000)
assert temporal["status"] == "COMPLETE" and len(temporal["windows"]) == 9
assert all(w["engine_status"] == "VALUE" for w in temporal["windows"])
receipt = {
    "freeze_sha256": approved, "run_id": run_id,
    "dev_local_requests": 12, "dev_temporal_windows": 9,
    "binary_sha256": env["executables"]["prometheus"]["sha256"],
    "reserved_io_before_approval": 0, "final_seed_calls_before_approval": 0,
    "timing_clarification": "Frozen resource code: 30 local repetitions, not stale config value 10; within-run repeats only."
}
approval_dir.mkdir(parents=True, exist_ok=False)
for domain, ids in SCOPES.items():
    token = {"schema":"phase5.execution-approval.v1", "freeze_sha256":approved,
             "run_id":run_id, "dataset_ids":list(ids)}
    with (approval_dir / (domain + ".json")).open("x") as f:
        json.dump(token, f, indent=2, sort_keys=True)
        f.write("\n")
(approval_dir/"MAC_DEV_PREFLIGHT.json").write_text(json.dumps(receipt, indent=2, sort_keys=True)+"\n")
print(json.dumps(preflight(run_id, approval_dir, out), indent=2, sort_keys=True))
PY

bash scripts/run_phase4fh_after_approval.sh "$RUN_ID" "$APPROVAL_DIR" "$OUTPUT_ROOT"
