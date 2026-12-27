"""Validate completed Mac outputs, write gate report, and seal review ZIP only with live evidence."""

import hashlib
import json
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "artifacts/phase4de_completion"
HISTORICAL = {
    "HistMergeBench_Phase3E_Validation.zip": "b387d2b876c2a144b24a93388d8c5c5d3161f7d56cedcb25c079902f1daa770f",
    "HistMergeBench_Phase4A_Review.zip": "3302de2998eb51450291bbf749ffd14b7c8e152bf08a1206595a1beee173604e",
    "HistMergeBench_Phase4A_R1_Review.zip": "932f10647bd780583997cfe118b6413457e71379577856369d8417bd4779aaa8",
    "HistMergeBench_Phase4BC_Review.zip": "108e96d8508462e3547617d0227f667a43bb80a69110d7f25b247f00f5544bf8",
    "HistMergeBench_Phase4DE_Review.zip": "9823c0510f32e59fe7d92220adb17b542f5c54b5c633d716094e229e79230c2c",
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def get(path):
    return json.loads((OUT / path).read_text())


def write(path, value):
    (OUT / path).write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def check():
    tool = get("engine/PROMTOOL_RESULTS.json")
    engine = get("engine/ENGINE_CONFORMANCE.json")
    diff = get("differential/DIFFERENTIAL_RESULTS.json")
    migration = get("migration/MIGRATION_RESULTS.json")
    resources = get("resources/RESOURCE_RESULTS.json")
    environment = get("ENVIRONMENT.json")
    test_log = (OUT / "TEST_LOG.txt").read_text()
    integrity = {}
    for name, expected in HISTORICAL.items():
        p = ROOT / name
        actual = sha(p.read_bytes()) if p.is_file() else None
        integrity[name] = {"expected_sha256": expected, "actual_sha256": actual, "preserved": expected == actual}
    write("CHECKPOINT_INTEGRITY.json", integrity)
    comparison = engine["comparison_summary"]
    g1 = (len(tool) == 2 and all(r["exit_code"] == 0 for r in tool) and
          engine["acceptance"]["accepted_histograms"] == 41 and
          engine["acceptance"]["accepted_samples"] == 40 and
          comparison["numeric_pairs"] > 0 and
          not any(comparison[key] for key in ("over_tolerance", "decision_mismatches", "unexpected_statuses",
                                                "denominator_mismatches", "exact_numerator_mismatches",
                                                "golden_mismatches", "migration_mismatches")) and
          diff["cohorts"] == 30 and diff["numeric_pairs"] > 0 and diff["mismatch_count"] == 0)
    windows = migration["windows"]
    guards = [w for w in windows if w["telemetry_coverage"]["reason"] != "COMPLETE"]
    stable = [w for w in windows if w["scenario_id"] in {"stable_custom_before", "stable_after"}]
    g2 = (len(windows) == 42 and len(stable) == 6 and all(w["engine_status"] == "VALUE" for w in stable)
          and all(w["engine_status"] != "BLOCKED_NOT_EXECUTED" for w in windows)
          and all(w["engine_status"].startswith("GUARD_WITHHELD") for w in guards)
          and all(w.get("engine") and w.get("query") and w.get("diagnostics") and
                  w.get("engine_numerator") and w.get("engine_denominator") for w in windows))
    runs = resources["runs"]
    g3 = (len(runs) == 27 and resources["failed_runs"] == 0 and all(r["status"] == "PASS" for r in runs)
          and all(r.get("payload_snappy_bytes", 0) > 0 and
                  r.get("live_tsdb_before_snapshot", {}).get("block_bytes", 0) > 0 and
                  r.get("snapshot_logical_bytes_including_head_and_blocks", 0) > 0 and
                  r.get("rss_sampled_peak_bytes", 0) > 0 and
                  r.get("timed_query_count") == 30 and r.get("accepted_batches") and
                  (r.get("arm") in {"classic_aligned", "counter_200ms"} or len(r.get("local_query_timed_ms", [])) == 10) and
                  r.get("count_value") == r.get("total_events") for r in runs))
    g4 = ("Ran 43 tests" in test_log and test_log.rstrip().endswith("OK") and
          all(v["preserved"] for v in integrity.values()) and
          environment.get("actual_sha256") == environment.get("expected_sha256"))
    gates = {"G1": "PASS" if g1 else "FAIL", "G2": "PASS" if g2 else "FAIL",
             "G3": "PASS" if g3 else "FAIL", "G4": "PASS" if g4 else "FAIL"}
    decision = "PASS" if all(gates[k] == "PASS" for k in gates) else "PARTIAL"
    measured = [r for r in runs if r["status"] == "PASS"]
    values = [r["absolute_difference"] for r in engine["records"] if r.get("absolute_difference") is not None]
    observed = {status: sum(w["engine_status"] == status for w in windows) for status in sorted({w["engine_status"] for w in windows})}
    decided = [w for w in windows if w["engine_status"] == "VALUE" and
               w.get("query_semantics") == "sampled cumulative rate window" and
               w["oracle"]["status"] in {"PASS", "BREACH"}]
    false_breach = sum(w["point_decision"] == "BREACH" and w["oracle"]["status"] == "PASS" for w in decided)
    missed_breach = sum(w["point_decision"] == "PASS" and w["oracle"]["status"] == "BREACH" for w in decided)
    results = {"decision": decision, "gates": gates,
               "tests_passed": 43 if g4 else None, "promtool_fixtures_passed": sum(x["exit_code"] == 0 for x in tool),
               "fixed_engine_records": len(engine["records"]), "fixed_numeric_pairs": len(values),
               "fixed_max_abs_difference": max(values, default=None),
               "differential_cohorts": diff["cohorts"], "differential_numeric_pairs": diff["numeric_pairs"],
               "differential_max_abs_difference": diff["max_absolute_difference"],
               "migration_windows_executed": len(windows), "migration_observed_statuses": observed,
               "migration_rate_vs_raw_decided_windows": len(decided),
               "migration_rate_vs_raw_false_breach": false_breach,
               "migration_rate_vs_raw_missed_breach": missed_breach,
               "resource_runs": len(runs), "resource_passed": len(measured),
               "resource_failed": resources["failed_runs"],
               "resource_measured_dimensions": ["accepted samples", "Snappy wire bytes", "live TSDB blocks",
                                                "WAL", "head", "snapshot", "RSS", "server CPU", "query timing"] if measured else []}
    write("VALIDATION_RESULTS.json", results)
    (OUT / "FINAL_DECISION.md").write_text(
        f"# Phase 4D–4E completion decision: {decision}\n\n"
        + "\n".join(f"- {k}: {v}" for k, v in gates.items()) + "\n\n"
        + "Linux evidence is historical context. This decision uses the Mac outputs in this directory. "
        + "No Phase 4F–4H or final campaign was started.\n")
    (OUT / "VALIDATION_REPORT.md").write_text(
        "# Phase 4D–4E Mac validation report\n\n"
        + f"Promtool fixtures passed: {results['promtool_fixtures_passed']}/2. "
        + f"Fixed engine records: {len(engine['records'])}; numeric pairs: {len(values)}; "
        + f"maximum absolute discrepancy: {results['fixed_max_abs_difference']}. "
        + f"Differential cohorts: {diff['cohorts']}; numeric pairs: {diff['numeric_pairs']}; "
        + f"maximum absolute discrepancy: {diff['max_absolute_difference']}; mismatches: {diff['mismatch_count']}.\n\n"
        + f"Migration windows executed: {len(windows)}/42; observed statuses: {json.dumps(observed, sort_keys=True)}. "
        + f"Among {len(decided)} rate/snapshot decisions with defined raw truth, false breaches: {false_breach}, "
        + f"missed breaches: {missed_breach}. Rate values and exact event-window truth are separate in each record; "
        + "these differences are diagnostic and do not imply an outage.\n\n"
        + f"Resource runs: {len(measured)}/27 passed; failed: {resources['failed_runs']}. "
        + "Per-run accepted counts, compressed wire bytes, live block metadata, snapshot/head/WAL sizes, "
        + "CPU, RSS and timing rows are in RESOURCE_RESULTS.json and QUERY_TIMINGS.csv. "
        + "These are descriptive smoke observations, not performance rankings.\n\n"
        + "| Gate | Decision |\n|---|---|\n" + "".join(f"| {k} | {v} |\n" for k, v in gates.items()))
    return results


def package(results):
    if results["decision"] != "PASS":
        raise RuntimeError("gates did not all pass; preserved outputs, no completed review ZIP created")
    paths = ["HistMergeBench_Phase4DE_Completion_Prompt.md", "HistMergeBench_Phase4DE_Codex_Prompt.md", "pyproject.toml"]
    for folder in ("src", "scripts", "tests", "docs", "fixtures", "examples", "artifacts/phase4de_completion"):
        paths.extend(str(p.relative_to(ROOT)) for p in (ROOT / folder).rglob("*") if p.is_file())
    paths = sorted(set(p for p in paths if not p.endswith((".pyc", ".zip")) and "__pycache__" not in p
                       and p != "artifacts/phase4de_completion/FILE_MANIFEST.json"))
    entries = []
    for name in paths:
        p = ROOT / name
        assert p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(ROOT)
        data = p.read_bytes()
        entries.append({"path": name, "bytes": len(data), "sha256": sha(data)})
    write("FILE_MANIFEST.json", {"files": entries, "excludes": ["self", "old ZIPs", "release binaries",
        "TSDB stores", "raw datasets", "virtual environments", "caches", "compiled Python", "secrets"]})
    names = paths + ["artifacts/phase4de_completion/FILE_MANIFEST.json"]
    target = ROOT / "HistMergeBench_Phase4DE_Completed_Review.zip"
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name in names:
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            z.writestr(info, (ROOT / name).read_bytes())
    with zipfile.ZipFile(target) as z:
        assert set(z.namelist()) == set(names) and len(z.namelist()) == len(names)
        for item in entries:
            blob = z.read(item["path"])
            assert len(blob) == item["bytes"] and sha(blob) == item["sha256"]
            assert blob == (ROOT / item["path"]).read_bytes()
        assert z.read("artifacts/phase4de_completion/FILE_MANIFEST.json") == (OUT / "FILE_MANIFEST.json").read_bytes()
    return {"zip": str(target), "sha256": sha(target.read_bytes()), "verified_entries": len(entries)}


def main():
    results = check()
    if results["decision"] != "PASS":
        print(json.dumps(results, sort_keys=True))
        sys.exit("completion gates incomplete; inspect VALIDATION_REPORT.md")
    print(json.dumps(package(results), sort_keys=True))


if __name__ == "__main__":
    main()
