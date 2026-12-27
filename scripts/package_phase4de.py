"""Seal the blocked Phase 4D–4E checkpoint without inventing live measurements."""

import csv
import hashlib
import json
import platform
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / "artifacts/phase4de"
ARCHIVES = {
    "Phase3E": "HistMergeBench_Phase3E_Validation.zip",
    "Phase4A": "HistMergeBench_Phase4A_Review.zip",
    "Phase4A_R1": "HistMergeBench_Phase4A_R1_Review.zip",
    "Phase4BC": "HistMergeBench_Phase4BC_Review.zip",
}
BEFORE = {
    "Phase3E": "b387d2b876c2a144b24a93388d8c5c5d3161f7d56cedcb25c079902f1daa770f",
    "Phase4A": "3302de2998eb51450291bbf749ffd14b7c8e152bf08a1206595a1beee173604e",
    "Phase4A_R1": "932f10647bd780583997cfe118b6413457e71379577856369d8417bd4779aaa8",
    "Phase4BC": "108e96d8508462e3547617d0227f667a43bb80a69110d7f25b247f00f5544bf8",
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write_json(name, value):
    (ART / name).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def main():
    ART.mkdir(parents=True, exist_ok=True)
    probes = json.loads((ART / "BLOCKER_PROBES.json").read_text())
    synthetic = json.loads((ART / "SYNTHETIC_INPUTS.json").read_text())
    migration = json.loads((ART / "MIGRATION_RESULTS.json").read_text())
    test_log = (ART / "TEST_LOG.txt").read_text()
    assert "Ran 38 tests" in test_log and test_log.rstrip().endswith("OK")
    assert synthetic["planned_method_cases"] == 180
    assert migration["summary"]["planned_windows"] == 42
    assert probes["loopback_bind"]["status"] == "BLOCKED"
    checks = {}
    for label, name in ARCHIVES.items():
        path = ROOT / name
        actual = digest(path.read_bytes()) if path.is_file() else None
        checks[label] = {"path": name, "pre_sha256": BEFORE[label], "post_sha256": actual,
                         "preserved": actual == BEFORE[label]}
    assert all(v["preserved"] for v in checks.values())
    write_json("CHECKPOINT_INTEGRITY.json", {"archives": checks, "status": "PASS"})

    import psutil
    environment = {
        "platform": platform.platform(), "machine": platform.machine(), "python": sys.version,
        "psutil": psutil.__version__, "host_prometheus_release": "3.17.0",
        "required_revision": "09044a3c117f4690a75518ae0ef591a9c7181939",
        "official_archive_url": "https://github.com/prometheus/prometheus/releases/download/v3.17.0/prometheus-3.17.0.darwin-arm64.tar.gz",
        "official_archive_sha256": "9b104a44c145964e774e03a846a81a7021afc2647410a8d486119ca72e8523df",
        "actual_archive_sha256": None, "prometheus_executable_sha256": None,
        "promtool_executable_sha256": None, "observed_version": None,
        "observed_revision": None, "binary_status": "BLOCKED_ARCHIVE_ABSENT",
        "loopback_status": "BLOCKED_BIND_EPERM", "probe_artifact": "artifacts/phase4de/BLOCKER_PROBES.json",
        "commands": [
            "PYTHONPATH=src:. python3.11 -m unittest discover -s tests -v",
            "PYTHONPATH=src:. python3.11 -m scripts.generate_phase4de_preflight",
            "PYTHONPATH=src:. python3.11 -m scripts.generate_phase4de_migration_plan",
            "python3.11 scripts/prepare_phase4de_binary.py --archive prometheus-3.17.0.darwin-arm64.tar.gz",
            "PYTHONPATH=src:. python3.11 scripts/run_phase4de_engine.py --prometheus /private/tmp/hmb-prometheus-3.17.0-darwin-arm64/prometheus --promtool /private/tmp/hmb-prometheus-3.17.0-darwin-arm64/promtool",
            "PYTHONPATH=src:. python3.11 scripts/run_phase4de_resources.py --prometheus /private/tmp/hmb-prometheus-3.17.0-darwin-arm64/prometheus",
        ],
    }
    write_json("ENVIRONMENT.json", environment)
    engine = {
        "status": "BLOCKED_NOT_EXECUTED", "reason": "Official archive absent; DNS and localhost bind blocked",
        "promtool_fixture_tests_planned": 12, "promtool_fixture_tests_executed": 0,
        "fixed_matrix_method_cases_planned": 180, "fixed_matrix_method_cases_executed": 0,
        "live_golden_cases_planned": 2, "live_golden_cases_executed": 0,
        "live_migration_cases_executed": 0, "differential_cohorts_executed": 0,
        "numeric_pairs_tested": 0, "max_abs_discrepancy": None,
        "mismatch_ledger": [], "raw_api_responses": [], "warnings": None, "infos": None,
        "inputs": "artifacts/phase4de/SYNTHETIC_INPUTS.json",
        "queries": "artifacts/phase4de/QUERY_PLAN.json",
    }
    write_json("ENGINE_CONFORMANCE.json", engine)
    (ART / "PROMTOOL_LOG.txt").write_text("NOT EXECUTED: official Prometheus 3.17.0 Darwin arm64 archive absent; localhost bind rejected by sandbox.\n")
    arms = synthetic["resource_arms"]
    resource = {
        "status": "BLOCKED_NOT_EXECUTED", "reason": engine["reason"],
        "planned_arms": arms, "planned_arm_count": len(arms),
        "planned_replicates_per_arm": 3, "planned_runs": len(arms) * 3,
        "executed_runs": 0, "successful_runs": 0, "failed_runs": 0,
        "matched_workload": {"sources": 16, "frames": 24, "new_observations_per_source_frame": 64,
                             "replicate_seeds": [42, 43, 44], "input_sha256_by_seed": synthetic["resource_replicate_input_sha256"]},
        "measurements": {"accepted_samples": None, "compressed_wire_bytes": None,
                         "uncompressed_wire_bytes": None, "tsdb_head_bytes": None,
                         "tsdb_wal_bytes": None, "tsdb_block_bytes": None,
                         "rss_bytes": None, "server_cpu_seconds": None,
                         "query_latency_ms": None}, "runs": [],
        "measurement_note": "Synthetic payload size is an offline fixture, not live arm-specific accepted wire usage.",
    }
    write_json("RESOURCE_RESULTS.json", resource)
    with (ART / "QUERY_TIMINGS.csv").open("w", newline="") as handle:
        csv.writer(handle).writerow(("run_id", "arm", "kind", "index", "milliseconds"))
    validation = {
        "decision": "BLOCKED", "gates": {"G1": "BLOCKED", "G2": "BLOCKED", "G3": "BLOCKED", "G4": "PASS_OFFLINE"},
        "tests": {"passed": 38, "failed": 0, "seeded_cases": 1700},
        "synthetic": {"method_cases_planned": 180, "method_cases_executed_live": 0,
                      "migration_windows_planned": 42, "migration_windows_executed_live": 0,
                      "resource_runs_planned": 27, "resource_runs_executed": 0},
        "numeric_maxima": {"model_engine_abs_difference": None, "resource_measured_maximum": None},
        "migration_oracle_counts": {k: migration["summary"][k] for k in
                                    ("oracle_pass", "oracle_breach", "oracle_undefined_empty", "coverage_duplicate", "coverage_missing")},
        "blocking_evidence": "artifacts/phase4de/BLOCKER_PROBES.json",
    }
    write_json("VALIDATION_RESULTS.json", validation)
    (ART / "FINAL_DECISION.md").write_text(
        "# Phase 4D–4E decision: BLOCKED\n\n"
        "G1 actual engine: BLOCKED. G2 temporal live validity: BLOCKED. G3 actual resources: BLOCKED. "
        "G4 offline regression/reproducibility: PASS. The official pinned Mac archive is absent, "
        "GitHub DNS failed, and this sandbox forbids a 127.0.0.1 socket bind. "
        "No live Prometheus or promtool case ran, and no resource dimension was measured. "
        "The 42-window migration ledger is a synthetic plan with independent oracle truth only. "
        "Final experiments and Phase 4F–4H are not approved by this checkpoint.\n\n"
        "To clear the gates, place the verified official archive locally and run the documented "
        "promtool, engine and 27-run resource commands in a normal Mac terminal with localhost sockets. "
        "Inspect and repair any live mismatch before revising this decision.\n")
    (ART / "VALIDATION_REPORT.md").write_text(
        "# Phase 4D–4E consolidated validation report\n\n"
        "## Executed\n\n"
        "`PYTHONPATH=src:. python3.11 -m unittest discover -s tests -v` passed 38/38 tests "
        "(32 original, 6 new; 1,700 seeded cases). The deterministic RW2 preflight generated "
        "79 series, 41 histogram samples, 40 float samples, 5,639 protobuf bytes and 1,513 Snappy bytes; "
        "180 fixed-matrix method plans. These fixture bytes were generated locally but never ingested. "
        "The independent synthetic migration ledger covers 14 scenarios × 3 windows = 42 windows: "
        "27 oracle PASS, 14 oracle BREACH, 1 undefined-empty, 1 duplicate-coverage, "
        "2 missing-coverage. All 42 engine outcomes are unavailable; false/missed breach counts are undefined. "
        "Historical archive hashes were preserved.\n\n"
        "## Blocked live validation\n\n"
        "Promtool: 0/12 original fixture assertions executed. Live API goldens: 0/2. "
        "Fixed matrix: 0/180 method cases. Separate differential cohorts: 0. "
        "Migration: 0/42 planned windows queried. Resources: 0/27 planned arm/repetition runs "
        "(9 arms × 3). Therefore model-engine numeric pairs = 0 and maximum discrepancy = null. "
        "Accepted wire bytes, TSDB head/WAL/blocks, RSS, server CPU and query timing are all unmeasured. "
        "No warnings/infos from a live API were observed. `BLOCKER_PROBES.json` records archive "
        "absence, curl DNS exit 6 and loopback bind EPERM. `PROMTOOL_LOG.txt` is an explicit nonexecution record.\n\n"
        "## Gate results\n\n"
        "| Gate | Result |\n|---|---|\n| G1 actual engine | BLOCKED |\n"
        "| G2 temporal live validity | BLOCKED |\n| G3 actual resource feasibility | BLOCKED |\n"
        "| G4 integrated offline regression | PASS |\n\n"
        "The packaged code is an unverified live harness. The next action is the pinned binary preparation "
        "and live execution in a normal Mac terminal; actual outputs require independent review.\n")

    include = ["HistMergeBench_Phase4DE_Codex_Prompt.md", "pyproject.toml"]
    for directory in ("src/histmergebench", "scripts", "tests", "docs", "examples", "fixtures",
                      "artifacts/phase4a", "artifacts/phase4ar1", "artifacts/phase4bc", "artifacts/phase4de"):
        include.extend(str(p.relative_to(ROOT)) for p in (ROOT / directory).rglob("*") if p.is_file())
    include = sorted(set(p for p in include if not p.endswith((".pyc", ".zip"))
                         and "__pycache__" not in p and not p.endswith("/FILE_MANIFEST.json")
                         or p in {"artifacts/phase4a/FILE_MANIFEST.json", "artifacts/phase4ar1/FILE_MANIFEST.json", "artifacts/phase4bc/FILE_MANIFEST.json"}))
    include = [p for p in include if p != "artifacts/phase4de/FILE_MANIFEST.json"]
    entries = []
    for name in include:
        path = ROOT / name
        assert path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(ROOT)
        blob = path.read_bytes()
        entries.append({"path": name, "sha256": digest(blob), "bytes": len(blob)})
    write_json("FILE_MANIFEST.json", {"version": "phase4de.v1", "excludes": ["self", "prior ZIPs", "binaries",
        "TSDB", "raw third-party data", "reserved Train-Ticket and GenTD26 data", "virtual environments", "caches", "compiled Python", "secrets"], "files": entries})
    names = include + ["artifacts/phase4de/FILE_MANIFEST.json"]
    target = ROOT / "HistMergeBench_Phase4DE_Review.zip"
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in names:
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, (ROOT / name).read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(target) as archive:
        assert archive.namelist() == names and len(archive.namelist()) == len(set(names))
        for entry in entries:
            blob = archive.read(entry["path"])
            assert digest(blob) == entry["sha256"] and len(blob) == entry["bytes"]
            disk = (ROOT / entry["path"]).read_bytes()
            assert blob == disk
        assert archive.read("artifacts/phase4de/FILE_MANIFEST.json") == (ART / "FILE_MANIFEST.json").read_bytes()
    print(json.dumps({"zip": str(target), "manifest_files_verified": len(entries),
                      "manifest_in_archive": True, "archive_sha256": digest(target.read_bytes())}, sort_keys=True))


if __name__ == "__main__":
    main()
