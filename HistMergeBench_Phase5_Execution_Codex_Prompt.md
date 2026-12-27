# HistMergeBench Paper 13 — Phase 5 authorized execution (December 25, 2026)

## Decision — proceed, no new implementation checkpoint

Independent review authorizes the immutable candidate freeze
`8678ce75832efa46b4a8eb706b3bfa9499bf148c335ed1f57e681e34b614a134`
for the already-preregistered Phase 5 campaign, subject to the existing Mac binary, five-token and output-context guards and the short local smoke below. The previous freeze 7d4d43fdd7786ce73d3b087e25fca51da3543d61eff71a47d7d820ed2c62c0ea is superseded and NOT approved.

Review ZIP SHA-256: 5ccb7ffb5d280e9ad84ffc76a3832bdab8620d6caf4db3ab6f035c42be32ab1c. All 90 listed files and 77 frozen files verified. Scientific config and source manifest byte-identical to Phase4FH; approved Mac environment byte-identical to Phase4DE completion. Independent Linux regression suite: 61/61 PASS (Python 3.12, only in-memory /private/tmp -> /tmp compatibility shim; Mac 3.11 suite reported 61/61). Same Prometheus 3.17.0 revision 09044a3c117f4690a75518ae0ef591a9c7181939: 6 DEV realizations, 54 windows evaluated (37 VALUE, 8 incomplete-coverage guards, 5 duplicate-coverage guards, 4 reset guards); measured local service 12/12 real requests, 10 contracts. One matched DEV resource pair (classic_aligned/custom_hetero), same 24,576 synthetic events, 40 numeric diagnostic rows and 40/40 containment, matched live-block coverage. All five domain guards/continuation and resume tested with a deliberately unrelated artificial freeze, fake tokens and fully mocked child processes, 3,217 explicit failed mock units covering all 31,276 planned IDs; rejected invalid fifth token before any child/output; resumed without rerunning domain children. These are DEV tests, not final results; Mac live amended DEV remained blocked in Codex's sandbox. No reserved raw I/O or final seed invocation was used in independent review.

## Authorized scope and constraints

- Single run ID: `phase5-final-v1`. Exactly five approval scopes: primary IDs 012–279 inclusive; synthetic_factorial; temporal_migration; resource_campaign; secondary_local. No 000–011 exploratory access, GenTD26, Illinois raw data, bulk clone, additional source or final seed changes. Use only the pinned source metadata, guarded loader, bounded transfers and declared generators.
- Keep all frozen bytes unchanged; do not regenerate or repackage the freeze or alter any thresholds, cohorts, source split, methods, seeds, inclusion, retries or analysis. Preserve previous archives and all output. One small metadata discrepancy discovered before any observations: the resource config still says local_query_repeats=10, while frozen implementation executes 30, consistent with the approved amendment's equal-repeat requirement. Treat the executed 30 as the predeclared comparison schedule (5 warmups + 30 measured repeats on each native ordering); record it as an explicit pre-execution clarification in reporting, not a code change or independent samples. Do not rewrite the frozen config.
- The prior Mac environment was validated and the new executable was recorded in the freeze. Verify its checksum/revision. Run only the tiny declared DEV checks below in normal Terminal BEFORE minting actual tokens or reading reserved inputs. If they fail, stop with the error (no remediation cycle, no false PASS).
- Final planned 26,800 primary cases (up to 482,400 method rows), 360 factorial scenarios/3,600 cases, 84 temporal realizations/756 lookback windows, 90 resource runs, 3 local-service scenarios/30 contracts. Total 31,276 case/run IDs. Preserve all failure/unavailable cases and logs without substitution. The local service is a controlled measured workload, not a second production trace.
- User prefers to avoid more verification-only packaging. Run the actual Phase 5 campaign after this authorization, then produce one review package of results. No manuscript or Phase 6 exploratory inference in this task.

## Execute on the real Mac Terminal, not the sandbox

Codex: if your sandbox denies localhost or outbound access, do not repeatedly attempt it, change frozen sources or assert that a blocked run passed. Give the following exact block to the user for execution in Terminal. The user should be present to start this authorized research run. If the repository path is different, use its actual canonical root; otherwise retain the stated path. The block does not alter frozen files. It mints actual tokens only after verifying the exact approved manifest, binary and DEV checks. It refuses to overwrite an existing token/output directory. A preexisting campaign must be resumed with the same run ID, approval directory, output root and stores, not restarted or replaced.

```bash
set -e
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
```

If the shell stops after creating approvals but before Phase 5 completes, diagnose the reported error without modifying frozen files. If it is an ordinary interruption and guard/context/identity remain intact, rerun ONLY the final bash command with the same exact paths. Failed units already committed remain failed; no selective retry. If integrity or correctness checks fail, stop and preserve the ledger. A missing pinned executable must be recovered using the preexisting checksum-verifying script, not replaced with a different build. Keep Mac awake/plugged in, budget several hours and adequate scratch. This is a planning estimate, not a guaranteed runtime.

## After Phase 5

Report all five domain statuses, expected/complete/failed/unavailable/not-started unit and case counts, actual method rows, primary coverage and the frozen primary analysis, temporal outcome/guard breakdown and resource pair eligibility (not population claims). Preserve the exact raw response annotations, result hashes, run context, token scope/date, timing clarification and actual binary provenance. No raw third-party input or per-row latency export. If incomplete, provide the explicit reason/ledger and resume instructions, not a success claim. Never remove failures. Package the immutable aggregate result manifests, analysis and concise validation report (exclude raw inputs, TSDB stores, binaries, caches; if full result output too large, keep verified on disk and provide compact review ZIP with manifest/index and required summaries, state omitted files). Name the review ZIP HistMergeBench_Phase5_Results_Review.zip. Supply one concise summary with run ID and freeze hash. Next stop is Phase 6 statistical analysis, not another benchmark implementation phase.
