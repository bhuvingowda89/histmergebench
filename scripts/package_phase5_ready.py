"""Build a checksum-verified, explicitly blocked Phase 5 preflight review checkpoint."""

import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import zipfile

from histmergebench.campaign import (load_config, planned_cases, validate_source_manifest,
                                     verify_freeze_manifest)
from scripts.phase4fh import validate

ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT / "HistMergeBench_Phase4FH_Review.zip"
OLD_SHA = "fd8298ed8b4b26d79c78832254fd794c6248f72d84ebb0d2e543dbb8468fd39a"
OLD_FREEZE = "7d4d43fdd7786ce73d3b087e25fca51da3543d61eff71a47d7d820ed2c62c0ea"
ART = ROOT / "artifacts/phase5_ready"
ACTIVE = ROOT / "artifacts/phase4fh"


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def emit(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n")


def entries(names):
    result = []
    for name in sorted(set(names)):
        path = ROOT / name
        if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(ROOT):
            raise RuntimeError("unsafe/missing package file: " + name)
        blob = path.read_bytes()
        result.append({"path": name, "bytes": len(blob), "sha256": digest(blob)})
    return result


def collect(folder, suffixes):
    return [str(p.relative_to(ROOT)) for p in (ROOT / folder).rglob("*")
            if p.is_file() and p.suffix in suffixes and "__pycache__" not in p.parts]


def main():
    ART.mkdir(parents=True, exist_ok=True)
    if digest(OLD.read_bytes()) != OLD_SHA:
        raise RuntimeError("approved Phase4FH archive changed")
    with zipfile.ZipFile(OLD) as archive:
        if digest(archive.read("artifacts/phase4fh/FREEZE_MANIFEST.json")) != OLD_FREEZE:
            raise RuntimeError("old freeze checkpoint changed")
        previous_config = archive.read("configs/phase4fh/candidate_v1.json")
    if previous_config != (ROOT / "configs/phase4fh/candidate_v1.json").read_bytes():
        raise RuntimeError("scientific configuration changed")
    emit(ART / "SCIENTIFIC_CONFIG_DIFF.json", {"schema": "phase5.scientific-diff.v1",
        "config_sha256_old": digest(previous_config),
        "config_sha256_new": digest((ROOT / "configs/phase4fh/candidate_v1.json").read_bytes()),
        "factor_threshold_target_seed_changes": [], "scientific_config_byte_identical": True})
    config, config_sha = load_config(ROOT / "configs/phase4fh/candidate_v1.json")
    source_bytes = (ACTIVE / "SOURCE_MANIFEST.json").read_bytes()
    with zipfile.ZipFile(ROOT / "HistMergeBench_Phase3E_Validation.zip") as archive:
        if source_bytes != archive.read("HistMergeBench_Phase3E/SOURCE_MANIFEST.json"):
            raise RuntimeError("source manifest changed")
    source = json.loads(source_bytes)
    validate_source_manifest(source)
    expected, counts = planned_cases(config, source)
    plan = json.loads((ACTIVE / "EXECUTION_PLAN.json").read_bytes())
    if plan["cases"] != expected or plan["counts"] != counts or len(expected) != 31276:
        raise RuntimeError("execution plan content mismatch")
    command = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py", "-v"]
    env = dict(os.environ, PYTHONPATH="src:.")
    trial = subprocess.run(command, cwd=ROOT, env=env, text=True, capture_output=True)
    test_log = trial.stdout + trial.stderr
    (ART / "TEST_LOG.txt").write_text(test_log)
    match = re.search(r"Ran (\d+) tests in", test_log)
    if trial.returncode != 0 or not match or not test_log.rstrip().endswith("OK") or " ... skipped" in test_log:
        raise RuntimeError("integrated test suite did not pass without skips")
    test_count = int(match.group(1))
    prior = {name: digest((ROOT / name).read_bytes()) for name in (
        "HistMergeBench_Phase3E_Validation.zip", "HistMergeBench_Phase4A_Review.zip",
        "HistMergeBench_Phase4A_R1_Review.zip", "HistMergeBench_Phase4BC_Review.zip",
        "HistMergeBench_Phase4DE_Review.zip", "HistMergeBench_Phase4DE_Completed_Review.zip",
        "HistMergeBench_Phase4FH_Review.zip")}
    emit(ART / "CHECKPOINT_INTEGRITY.json", {"archives": prior, "old_freeze_sha256": OLD_FREEZE})
    emit(ART / "ENVIRONMENT.json", {"platform": platform.platform(), "machine": platform.machine(),
        "python": sys.version, "test_command": command, "test_exit_code": trial.returncode,
        "tests_discovered": test_count, "tests_passed": test_count, "test_skips": 0,
        "psutil_version": importlib.metadata.version("psutil"),
        "prometheus_executable_sha256": json.loads((ROOT / "artifacts/phase4de_completion/ENVIRONMENT.json").read_bytes())["executables"]["prometheus"]["sha256"],
        "reserved_raw_accessed": False,
        "final_seeds_executed": False, "phase5_executed": False,
        "local_http_probe": "BLOCKED_SANDBOX_SOCKET_BIND_PERMISSION",
        "temporal_probe": "BLOCKED_SANDBOX_SOCKET_BIND_PERMISSION"})
    source_names = ["pyproject.toml", "artifacts/phase4fh/SOURCE_MANIFEST.json",
                    "artifacts/phase4fh/EXECUTION_PLAN.json",
                    "artifacts/phase4fh/RESOURCE_ACCOUNTING_DEV.json",
                    "artifacts/phase4de_completion/ENVIRONMENT.json"]
    for folder in ("src/histmergebench", "scripts", "configs/phase4fh", "docs/phase4fh",
                   "tests", "fixtures", "examples"):
        source_names += collect(folder, {".py", ".sh", ".json", ".md", ".csv", ".txt"})
    source_names.append("artifacts/phase5_ready/ENVIRONMENT.json")
    freeze = {"schema": "phase4fh.freeze.v1", "candidate": "phase5.ready.preflight.v1",
              "config_sha256": config_sha, "files": entries(source_names)}
    blob = (json.dumps(freeze, indent=2, sort_keys=True) + "\n").encode()
    (ACTIVE / "FREEZE_MANIFEST.json").write_bytes(blob)
    (ART / "FREEZE_MANIFEST.json").write_bytes(blob)
    freeze_sha = digest(blob)
    (ACTIVE / "FREEZE_MANIFEST.sha256").write_text(freeze_sha + "\n")
    (ART / "FREEZE_MANIFEST.sha256").write_text(freeze_sha + "\n")
    verify_freeze_manifest(ROOT, ACTIVE / "FREEZE_MANIFEST.json", freeze_sha)
    validate(freeze=True)
    blockers = [
        "Live Mac temporal and measured-local DEV probes could not bind localhost in the sandbox.",
        "A matched resource DEV pair could not run because the local engine requires the same blocked socket bind.",
        "End-to-end driver continuation with five artificial approval tokens remains unverified; no real approval was created.",
    ]
    emit(ART / "VALIDATION_RESULTS.json", {"status": "BLOCKED", "freeze_sha256": freeze_sha,
        "old_freeze_sha256": OLD_FREEZE, "old_hash_superseded": True, "new_hash_approved": False,
        "tests_passed": test_count, "test_skips": 0, "planned_cases": len(expected),
        "planned_counts": counts, "final_raw_files_read": 0, "final_seeds_executed": 0,
        "blockers": blockers})
    (ART / "VALIDATION_REPORT.md").write_text(
        "# Phase 5 preflight amendment: BLOCKED\n\n"
        f"Old freeze `{OLD_FREEZE}` superseded; new freeze `{freeze_sha}` is NOT YET APPROVED. "
        f"The exact 31,276-case plan and {test_count} integrated tests passed. "
        "The earlier Phase4FH ZIP is byte-identical. No reserved raw data, final seed or Phase 5 run was used.\n\n"
        "Completed changes: full primary file-universe guard; bounded downloads and transport retries; explicit "
        "failure cases, single-commit receipts and accounting; absent-cluster sensitivity; shared temporal sample "
        "membership and separate rate/snapshot diagnostics; secondary failure IDs and alignment labels; "
        "read-only five-token preflight and hash-bound domain ledgers; untimed resource accuracy matrix "
        "and comparable local timing repetitions.\n\n"
        "Remaining acceptance blockers:\n" + "".join(f"- {x}\n" for x in blockers) +
        "\nThe Mac sandbox rejected the 950001 12-request loopback probe with PermissionError at socket bind. "
        "Earlier approved smoke evidence is included as aggregate accounting only. "
        "Future Phase 5 command after separate explicit approval: "
        "`bash scripts/run_phase4fh_after_approval.sh RUN_ID APPROVAL_DIRECTORY OUTPUT_ROOT`.\n")
    (ART / "FINAL_DECISION.md").write_text(
        "# Phase 5 ready review decision: BLOCKED\n\n"
        f"Superseded freeze: `{OLD_FREEZE}`. New freeze: `{freeze_sha}`; NOT YET APPROVED.\n\n"
        f"The integrated Mac suite passed {test_count} tests, and the 31,276 planned case/run IDs "
        "match the frozen execution plan. The remaining live DEV checks require a localhost bind "
        "that this sandbox denied. The matched resource DEV pair and five-token driver continuation "
        "remain unverified. This checkpoint is for independent review only. No authorization was "
        "created, no final seed was invoked, and no reserved raw input was opened.\n")
    (ART / "AMENDMENT_CHANGELOG.md").write_text(
        "# Bounded amendment\n\n"
        "Primary: strict 268-ID guard, missingness, receipts, scenario universe (test_phase5_preflight).\n\n"
        "Temporal: shared event selection, reset/epoch membership, rate and snapshot diagnostics (test_phase5_preflight).\n\n"
        "Resources: untimed threshold/target diagnostics; local 30 query repetitions.\n\n"
        "Secondary: explicit failure case IDs and classic alignment tags.\n\n"
        "Driver: plan-derived expected manifests, unit hashes, domain statuses and safe continuation (test_phase5_preflight).\n\n"
        "Package: tests and original environment included; structured actual test count.\n\n"
        "Scientific config/factor/seed diff: none; byte identity checked against Phase4FH ZIP.\n")
    review = sorted(set(source_names + collect("artifacts/phase5_ready", {".json", ".md", ".txt"}) +
                        ["artifacts/phase4fh/FREEZE_MANIFEST.json", "artifacts/phase4fh/FREEZE_MANIFEST.sha256",
                         "HistMergeBench_Phase5_Preflight_Codex_Prompt.md"]))
    review = [x for x in review if x != "artifacts/phase5_ready/FILE_MANIFEST.json"]
    file_manifest = {"schema": "phase5.ready.review-files.v1", "files": entries(review)}
    emit(ART / "FILE_MANIFEST.json", file_manifest)
    names = review + ["artifacts/phase5_ready/FILE_MANIFEST.json"]
    path = ART / "HistMergeBench_Phase5_Ready_Review.zip"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in names:
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, (ROOT / name).read_bytes())
    with zipfile.ZipFile(path) as archive:
        if archive.namelist() != names or len(set(names)) != len(names):
            raise RuntimeError("ZIP entry set mismatch")
        for item in file_manifest["files"]:
            stored = archive.read(item["path"])
            if len(stored) != item["bytes"] or digest(stored) != item["sha256"] or stored != (ROOT / item["path"]).read_bytes():
                raise RuntimeError("ZIP/disk manifest mismatch")
    print(json.dumps({"zip": str(path), "zip_sha256": digest(path.read_bytes()),
                      "freeze_sha256": freeze_sha, "tests_passed": test_count,
                      "files_verified": len(file_manifest["files"]), "status": "BLOCKED"}, sort_keys=True))


if __name__ == "__main__":
    main()
