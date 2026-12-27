"""Seal Phase 4F–4H candidate freeze and checksum-verified independent review ZIP."""

import hashlib
import json
from pathlib import Path
import platform
import sys
import zipfile

from histmergebench.campaign import load_config, planned_cases, validate_source_manifest, verify_freeze_manifest

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / "artifacts/phase4fh"
PRIOR = {
    "HistMergeBench_Phase3E_Validation.zip": "b387d2b876c2a144b24a93388d8c5c5d3161f7d56cedcb25c079902f1daa770f",
    "HistMergeBench_Phase4A_Review.zip": "3302de2998eb51450291bbf749ffd14b7c8e152bf08a1206595a1beee173604e",
    "HistMergeBench_Phase4A_R1_Review.zip": "932f10647bd780583997cfe118b6413457e71379577856369d8417bd4779aaa8",
    "HistMergeBench_Phase4BC_Review.zip": "108e96d8508462e3547617d0227f667a43bb80a69110d7f25b247f00f5544bf8",
    "HistMergeBench_Phase4DE_Review.zip": "9823c0510f32e59fe7d92220adb17b542f5c54b5c633d716094e229e79230c2c",
    "HistMergeBench_Phase4DE_Completed_Review.zip": "c6bd3081019048f28014d2cefbabc6852150d0b30b01ef7079b15040c5b9f24c",
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def dump(name, value):
    (ART / name).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def entries(paths):
    items = []
    for name in sorted(set(paths)):
        path = ROOT / name
        assert path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(ROOT)
        blob = path.read_bytes()
        items.append({"path": name, "sha256": sha(blob), "bytes": len(blob)})
    return items


def source_paths():
    selected = ["pyproject.toml", "artifacts/phase4fh/SOURCE_MANIFEST.json",
                "artifacts/phase4de_completion/VALIDATION_RESULTS.json",
                "artifacts/phase4de_completion/CHECKPOINT_INTEGRITY.json"]
    for folder in ("src/histmergebench", "scripts", "configs/phase4fh", "docs/phase4fh", "fixtures", "examples"):
        selected.extend(str(p.relative_to(ROOT)) for p in (ROOT / folder).rglob("*") if p.is_file() and
                        p.suffix in {".py", ".sh", ".json", ".md", ".csv", ".txt"})
    return sorted(set(selected))


def main():
    ART.mkdir(parents=True, exist_ok=True)
    config, config_sha = load_config(ROOT / "configs/phase4fh/candidate_v1.json")
    with zipfile.ZipFile(ROOT / "HistMergeBench_Phase3E_Validation.zip") as phase3e:
        original_source_bytes = phase3e.read("HistMergeBench_Phase3E/SOURCE_MANIFEST.json")
    if (ART / "SOURCE_MANIFEST.json").read_bytes() != original_source_bytes:
        raise RuntimeError("Phase 3E source manifest bytes changed")
    source = json.loads((ART / "SOURCE_MANIFEST.json").read_bytes())
    validate_source_manifest(source)
    _, counts = planned_cases(config, source)
    dev = json.loads((ART / "DEV_SUMMARY.json").read_bytes())
    if dev["resumed_pass"]["cases_complete"] != 20 or dev["resumed_pass"]["method_rows"] != 360:
        raise RuntimeError("DEV ledger incomplete")
    test_log = (ART / "TEST_LOG.txt").read_text()
    if "Ran 51 tests" not in test_log or not test_log.rstrip().endswith("OK"):
        raise RuntimeError("integrated tests did not pass")
    integrity = {name: {"pre_sha256": expected, "post_sha256": sha((ROOT / name).read_bytes()) if (ROOT / name).is_file() else None}
                 for name, expected in PRIOR.items()}
    if any(value["pre_sha256"] != value["post_sha256"] for value in integrity.values()):
        raise RuntimeError("prior checkpoint archive changed")
    dump("CHECKPOINT_INTEGRITY.json", integrity)
    import psutil
    env = {"platform": platform.platform(), "machine": platform.machine(), "python": sys.version,
           "psutil": psutil.__version__, "prometheus_pin": "3.17.0",
           "prometheus_revision": "09044a3c117f4690a75518ae0ef591a9c7181939",
           "approved_4de_results": "artifacts/phase4de_completion/VALIDATION_RESULTS.json",
           "commands": ["bash scripts/run_phase4fh_readiness.sh",
                        "PYTHONPATH=src:. python3.11 scripts/phase4fh.py validate"],
           "final_campaign_executed": False, "reserved_raw_accessed": False}
    dump("ENVIRONMENT.json", env)
    frozen = source_paths() + ["artifacts/phase4fh/ENVIRONMENT.json"]
    freeze = {"schema": "phase4fh.freeze.v1", "candidate": "phase4fh.candidate.v1",
              "config_sha256": config_sha, "files": entries(frozen)}
    previous_freeze_sha = ((ART / "FREEZE_MANIFEST.sha256").read_text().strip()
                           if (ART / "FREEZE_MANIFEST.sha256").is_file() else None)
    freeze_blob = (json.dumps(freeze, indent=2, sort_keys=True) + "\n").encode()
    (ART / "FREEZE_MANIFEST.json").write_bytes(freeze_blob)
    freeze_sha = sha(freeze_blob)
    if previous_freeze_sha is not None and previous_freeze_sha != freeze_sha:
        dump("SUPERSEDED_CANDIDATE.json", {"previous_candidate_sha256": previous_freeze_sha,
             "replacement_candidate_sha256": freeze_sha,
             "reason": "Pre-review seed isolation and regression hardening; no execution approval existed"})
    (ART / "FREEZE_MANIFEST.sha256").write_text(freeze_sha + "\n")
    verify_freeze_manifest(ROOT, ART / "FREEZE_MANIFEST.json", freeze_sha)
    accounting = json.loads((ART / "RESOURCE_ACCOUNTING_DEV.json").read_bytes())
    calibration = json.loads((ART / "SECONDARY_CALIBRATION_DEV.json").read_bytes())
    validation = {"decision": "READY_FOR_INDEPENDENT_FREEZE_REVIEW", "gates": {"F": "PASS", "G": "PASS", "H": "PASS"},
                  "freeze_sha256": freeze_sha, "planned_counts": counts,
                  "previous_candidate_sha256": previous_freeze_sha if previous_freeze_sha != freeze_sha else None,
                  "dev_contract_cases": 20, "dev_method_rows": 360, "temporal_dev_windows": 9,
                  "approved_smoke_pairs_checked": accounting["pairs_checked"],
                  "approved_smoke_live_block_pairs_unavailable": accounting["unpaired_pairs"],
                  "secondary_choice": "measured_local_service_fallback",
                  "secondary_dev_core_requests": calibration["requests"],
                  "optional_exploratory_parity": "SKIPPED_NO_RAW_ACCESS",
                  "tests_passed": 51, "final_seeds_executed": 0, "reserved_raw_files_accessed": 0,
                  "future_runtime_estimate": "1-3 hours, broad planning range",
                  "future_disk_estimate": "2-5 GiB scratch, broad planning range"}
    dump("VALIDATION_RESULTS.json", validation)
    (ART / "FINAL_DECISION.md").write_text(
        "# Phase 4F–4H decision: READY FOR INDEPENDENT FREEZE REVIEW\n\n"
        f"Candidate freeze SHA-256: `{freeze_sha}`. F/G/H readiness gates PASS on metadata, synthetic DEV and "
        "approved prior smoke accounting. This is not permission for Phase 5 or final data access. "
        "No approval file exists in this checkpoint. The independent reviewer must inspect the mechanical reserved-role "
        "adapter and candidate protocol before granting any separate execution authorization.\n")
    (ART / "VALIDATION_REPORT.md").write_text(
        "# Phase 4F–4H consolidated validation\n\n"
        f"Plan: {counts['primary_contract_cases']} primary contract cases / {counts['primary_method_rows_max']} maximum method rows; "
        f"{counts['synthetic_scenarios']} factorial scenarios / {counts['synthetic_contract_cases']} cases / "
        f"{counts['synthetic_method_rows']} method rows; {counts['temporal_realizations']} migration realizations / "
        f"{counts['temporal_window_lookback_cases']} lookback cases; {counts['resource_runs']} resource runs; "
        f"{counts['secondary_scenarios']} controlled local-service scenarios / "
        f"{counts['secondary_contract_cases']} contract cases. "
        "All are planned, not executed final outcomes.\n\n"
        f"Integrated tests: 51/51. DEV: {dev['resumed_pass']['cases_complete']} contract cases / "
        f"{dev['resumed_pass']['method_rows']} method rows after interrupted checkpoint/resume; nine W-matched "
        "temporal DEV windows planned. Approved 4D–4E smoke accounting checked "
        f"{accounting['pairs_checked']} block-byte pairs and withheld {accounting['unpaired_pairs']} for unequal coverage. "
        f"Local-service core calibration: {calibration['requests']} actual DEV requests, median "
        f"{calibration['median_ms']} ms; no final loopback trace. Exploratory Train-Ticket parity: SKIPPED. "
        "Power artifact is assumption-only.\n\n"
        f"Freeze: {len(freeze['files'])} exact source/config/docs/fixture/environment files, SHA-256 `{freeze_sha}`; "
        "all previous review ZIP hashes match. No reserved raw access, GenTD26 access, final seed or Phase 5 run. "
        "Future planning estimate: 1–3 hours and 2–5 GiB scratch, uncertain.\n\n"
        "| Gate | Decision | Evidence |\n|---|---|---|\n"
        "| F | PASS | Immutable plan, DEV ledger/resume, four RQ drivers/fixtures |\n"
        "| G | PASS | Metadata-only eligibility, fallback, analysis fixtures and power sensitivity |\n"
        "| H | PASS | Fail-closed pre-I/O guard, freeze hash, 51 tests, prior integrity |\n")
    review_paths = ["HistMergeBench_Phase4FH_Codex_Prompt.md", "pyproject.toml"]
    for folder in ("src/histmergebench", "scripts", "configs/phase4fh", "docs/phase4fh", "fixtures", "examples", "artifacts/phase4fh"):
        review_paths.extend(str(p.relative_to(ROOT)) for p in (ROOT / folder).rglob("*") if p.is_file())
    review_paths += ["artifacts/phase4de_completion/VALIDATION_RESULTS.json",
                     "artifacts/phase4de_completion/CHECKPOINT_INTEGRITY.json"]
    review_paths = sorted(set(p for p in review_paths if not p.endswith((".pyc", ".zip")) and
                              "__pycache__" not in p and "/dev_units_old/" not in p and
                              p != "artifacts/phase4fh/FILE_MANIFEST.json"))
    file_manifest = {"schema": "phase4fh.review-files.v1", "files": entries(review_paths),
                     "excludes": ["self", "prior ZIPs", "TSDB directories", "release binaries", "raw external data",
                                  "per-row traces", "caches", "compiled Python", "virtual environments", "approval files"]}
    dump("FILE_MANIFEST.json", file_manifest)
    names = review_paths + ["artifacts/phase4fh/FILE_MANIFEST.json"]
    zip_path = ROOT / "HistMergeBench_Phase4FH_Review.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in names:
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, (ROOT / name).read_bytes())
    with zipfile.ZipFile(zip_path) as archive:
        if archive.namelist() != names or len(set(names)) != len(names):
            raise RuntimeError("review ZIP path mismatch")
        for item in file_manifest["files"]:
            data = archive.read(item["path"])
            if len(data) != item["bytes"] or sha(data) != item["sha256"] or data != (ROOT / item["path"]).read_bytes():
                raise RuntimeError("review ZIP entry disagrees with manifest or disk")
        if archive.read("artifacts/phase4fh/FILE_MANIFEST.json") != (ART / "FILE_MANIFEST.json").read_bytes():
            raise RuntimeError("review ZIP manifest mismatch")
    print(json.dumps({"zip": str(zip_path), "zip_sha256": sha(zip_path.read_bytes()),
                      "file_manifest_verified": len(file_manifest["files"]),
                      "freeze_sha256": freeze_sha}, sort_keys=True))


if __name__ == "__main__":
    main()
