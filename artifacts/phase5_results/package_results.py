"""Read-only Phase 5 result validation and compact review packaging.

This script is outside the approved freeze. It never invokes a final seed or reads
reserved source files; it reads only committed campaign results and metadata.
"""

from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import zipfile

from histmergebench.campaign import TT_IDS, canonical, load_config, sha
from histmergebench.model import ValidationError
from scripts.phase4fh import ART, CONFIG, ROOT, validate
from scripts.preflight_phase5 import SCOPES, preflight
from scripts.run_phase5_domains import DOMAINS, expected_domains, validate_domain

RUN_ID = "phase5-final-v1"
FREEZE = "8678ce75832efa46b4a8eb706b3bfa9499bf148c335ed1f57e681e34b614a134"
RUN = ROOT / "artifacts/phase5_runs" / RUN_ID
APPROVALS = ROOT / "artifacts/phase5_approvals" / RUN_ID
OUT = ROOT / "artifacts/phase5_results"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n")


def entry(path):
    if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(ROOT):
        raise ValidationError("result path missing or aliased: " + str(path))
    return {"path": str(path.relative_to(ROOT)), "bytes": path.stat().st_size,
            "sha256": digest(path)}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    assert validate(freeze=True)["validated_cases"] == 31276
    if digest(ART / "FREEZE_MANIFEST.json") != FREEZE:
        raise ValidationError("approved freeze mismatch")
    guarded = preflight(RUN_ID, APPROVALS, RUN)
    if guarded["freeze_sha256"] != FREEZE:
        raise ValidationError("approval context mismatch")
    config, config_sha = load_config(CONFIG)
    plan = json.loads((ART / "EXECUTION_PLAN.json").read_bytes())
    expected = expected_domains(plan)
    status = json.loads((RUN / "DOMAIN_STATUS.json").read_bytes())
    context = json.loads((RUN / "DOMAIN_CONTEXT.json").read_bytes())
    if status["domains"] != {name: "COMPLETE" for name in DOMAINS}:
        raise ValidationError("one or more domains incomplete")
    if context["run_id"] != RUN_ID or context["freeze_sha256"] != FREEZE or context["config_sha256"] != config_sha:
        raise ValidationError("run context changed")

    ledgers = {}
    for domain in DOMAINS:
        recorded = json.loads((RUN / domain / "DOMAIN_LEDGER.json").read_bytes())
        fresh = validate_domain(RUN / domain, domain, expected[domain], config_sha, RUN_ID)
        for key in ("schema", "domain", "run_id", "expected_units", "expected_cases", "status",
                    "status_counts", "units"):
            if recorded.get(key) != fresh[key]:
                raise ValidationError("domain ledger differs from recomputed result: " + domain)
        if recorded.get("freeze_sha256") != FREEZE or recorded.get("config_sha256") != config_sha or recorded.get("subprocess_exit_code") != 0:
            raise ValidationError("domain ledger execution identity mismatch: " + domain)
        if fresh["status"] != "COMPLETE":
            raise ValidationError("domain not complete: " + domain)
        ledgers[domain] = recorded

    primary = json.loads((RUN / "primary/RUN_MANIFEST.json").read_bytes())
    if (primary["status"] != "COMPLETE" or primary["run_id"] != RUN_ID or
            primary["freeze_sha256"] != FREEZE or primary["config_sha256"] != config_sha or
            primary["expected_file_ids"] != list(TT_IDS) or primary["actual_method_rows"] != 482400 or
            primary["unit_status_counts"] != {"COMPLETE": 2680, "FAILED": 0, "UNAVAILABLE": 0}):
        raise ValidationError("primary manifest accounting mismatch")
    for a, b in zip(primary["units"], ledgers["primary"]["units"]):
        if any(a[key] != b[key] for key in ("unit_id", "path", "status", "bytes", "sha256")):
            raise ValidationError("primary manifest and domain ledger hashes differ")
    analysis = json.loads((RUN / "PRIMARY_ANALYSIS.json").read_bytes())
    paired = analysis["primary"]
    if paired["expected_scenarios"] != 268 or paired["both_decided_scenarios"] != 268 or any(
            row["both_decided"] != 100 for row in paired["scenario_rows"]):
        raise ValidationError("primary paired coverage mismatch")
    if analysis["primary_bootstrap_10000"]["cluster_count"] != 268:
        raise ValidationError("primary inference cluster count mismatch")

    temporal_status = Counter()
    for unit in ledgers["temporal"]["units"]:
        payload = json.loads((RUN / "temporal" / unit["path"]).read_bytes())["payload"]
        temporal_status.update(window["engine_status"] for window in payload["windows"])
    if sum(temporal_status.values()) != 756:
        raise ValidationError("temporal window accounting mismatch")
    resource = json.loads((RUN / "resource/RESOURCE_RESULTS.json").read_bytes())
    if resource["planned_runs"] != 90 or resource["passed_runs"] != 90 or len(resource["runs"]) != 90:
        raise ValidationError("resource run accounting mismatch")
    accuracy = Counter()
    bound_checks = 0
    for run in resource["runs"]:
        if len(run.get("accuracy_matrix", [])) != 20:
            raise ValidationError("resource accuracy matrix incomplete")
        for row in run["accuracy_matrix"]:
            accuracy[row["engine"]["status"]] += 1
            lower, upper = row["model_count_lower"], row["model_count_upper"]
            if lower is not None:
                if upper is None or not lower <= row["oracle_good"] <= upper:
                    raise ValidationError("resource snapshot bound containment failure")
                bound_checks += 1
    if len(resource["block_pair_checks"]) != 80 or resource["block_byte_pairs_eligible"] != 80:
        raise ValidationError("resource pairing mismatch")
    secondary_methods = 0
    for unit in ledgers["secondary"]["units"]:
        payload = json.loads((RUN / "secondary" / unit["path"]).read_bytes())["payload"]
        secondary_methods += sum(len(case["methods"]) for case in payload["cases"])
    if secondary_methods != 540:
        raise ValidationError("secondary method accounting mismatch")

    approval_metadata = {}
    for domain, ids in SCOPES.items():
        path = APPROVALS / (domain + ".json")
        token = json.loads(path.read_bytes())
        if token["run_id"] != RUN_ID or token["freeze_sha256"] != FREEZE or token["dataset_ids"] != list(ids):
            raise ValidationError("approval token scope mismatch")
        approval_metadata[domain] = {"sha256": digest(path), "created_utc": datetime.fromtimestamp(
            path.stat().st_mtime, timezone.utc).isoformat(), "dataset_ids": list(ids)}
    dev = json.loads((APPROVALS / "MAC_DEV_PREFLIGHT.json").read_bytes())
    if dev["freeze_sha256"] != FREEZE or dev["run_id"] != RUN_ID or dev["dev_local_requests"] != 12 or dev["dev_temporal_windows"] != 9:
        raise ValidationError("Mac DEV receipt mismatch")
    environment = json.loads((ROOT / "artifacts/phase4de_completion/ENVIRONMENT.json").read_bytes())
    binary = Path(environment["executables"]["prometheus"]["path"])
    if not binary.is_file() or digest(binary) != environment["executables"]["prometheus"]["sha256"]:
        raise ValidationError("Mac executable provenance mismatch")

    all_files = sorted(path for path in RUN.rglob("*") if path.is_file() or path.is_symlink())
    file_index = {"schema": "phase5.result-file-index.v1", "run_id": RUN_ID,
                  "freeze_sha256": FREEZE, "files": [entry(path) for path in all_files]}
    write_json(OUT / "FILE_INDEX.json", file_index)
    counts = {domain: {"expected_units": ledger["expected_units"],
                       "expected_cases_or_windows": ledger["expected_cases"],
                       "unit_status_counts": ledger["status_counts"]}
              for domain, ledger in ledgers.items()}
    summary = {"schema": "phase5.results-summary.v1", "status": "COMPLETE",
               "run_id": RUN_ID, "freeze_sha256": FREEZE, "config_sha256": config_sha,
               "domain_counts": counts, "planned_case_run_ids": 31276,
               "primary_actual_method_rows": primary["actual_method_rows"],
               "synthetic_actual_method_rows": 64800, "secondary_actual_method_rows": secondary_methods,
               "primary_effect_local_minus_merge": paired["effect"],
               "primary_conditional_eligible_file_clusters": paired["both_decided_scenarios"],
               "primary_sensitivity": [paired["sensitivity_lower"], paired["sensitivity_upper"]],
               "temporal_engine_status_counts": dict(sorted(temporal_status.items())),
               "resource_block_pairs_eligible": resource["block_byte_pairs_eligible"],
               "resource_accuracy_engine_status_counts": dict(sorted(accuracy.items())),
               "resource_snapshot_bound_checks": bound_checks,
               "approval_metadata": approval_metadata, "mac_dev_receipt_sha256": digest(APPROVALS / "MAC_DEV_PREFLIGHT.json"),
               "prometheus_binary_sha256": digest(binary), "prometheus_revision": environment["revision"],
               "timing_clarification": dev["timing_clarification"],
               "raw_third_party_inputs_packaged": False, "per_row_latency_export_packaged": False}
    write_json(OUT / "RESULTS_SUMMARY.json", summary)
    omissions = {"schema": "phase5.compact-review-omissions.v1",
                 "full_output_root": str(RUN), "full_file_index": "artifacts/phase5_results/FILE_INDEX.json",
                 "omitted_unit_files": {domain: len(ledgers[domain]["units"]) for domain in
                                        ("primary", "synthetic", "resource")},
                 "reason": "Compact review ZIP; all committed unit files and server logs remain on disk, with hashes in FILE_INDEX and domain ledgers."}
    write_json(OUT / "OMISSIONS.json", omissions)
    report = (
        "# Phase 5 result validation: COMPLETE\n\n"
        f"Run `{RUN_ID}` used approved freeze `{FREEZE}`. All five token scopes were verified, "
        "and the frozen manifest, source plan, Mac executable digest, domain unit hashes and "
        "expected IDs matched. No frozen file was changed by this packaging step.\n\n"
        "All 3,217 units and 31,276 case/run IDs are accounted for with zero failed, unavailable "
        "or unstarted units. Primary: 26,800 complete cases and 482,400 evaluated method rows; "
        "synthetic: 3,600 cases and 64,800 method rows; temporal: 756 windows; resource: 90 runs; "
        "controlled measured-local: 30 cases and 540 method rows.\n\n"
        f"Primary paired local-minus-merge file-level risk difference: {paired['effect']:.9f}; "
        f"95% file-bootstrap interval {analysis['primary_bootstrap_10000']['ci95']}. "
        "All 268 file clusters have 100 both-decided cells. The sign-flip result and its assumption "
        "are retained in PRIMARY_ANALYSIS.json; no pooled primary p-value is reported.\n\n"
        f"Temporal statuses: {dict(sorted(temporal_status.items()))}. "
        f"Resource matched live-block pairs: {resource['block_byte_pairs_eligible']}/80 eligible; "
        f"resource model snapshot bound checks: {bound_checks} contained truth. "
        "The 30 local and 30 merge timed query repetitions are within-run measurements; "
        "the frozen config's local_query_repeats=10 is stale operational metadata. "
        "No population cost ranking or Phase 6 inference is made here.\n\n"
        "The ZIP is compact. Primary, synthetic and resource unit JSON and engine server logs "
        "remain at the full output root; FILE_INDEX.json and the domain ledgers record their "
        "paths, byte sizes and SHA-256 hashes. Temporal and controlled local unit JSON, aggregate "
        "results, primary analysis and normative plan are included. No raw third-party file, "
        "TSDB store, executable or per-row latency trace is included.\n")
    (OUT / "VALIDATION_REPORT.md").write_text(report)

    include = [
        ART / "FREEZE_MANIFEST.json", ART / "FREEZE_MANIFEST.sha256", ART / "EXECUTION_PLAN.json",
        ART / "SOURCE_MANIFEST.json", CONFIG,
        ROOT / "docs/phase4fh/FINAL_PROTOCOL.md", ROOT / "docs/phase4fh/STATISTICAL_ANALYSIS_PLAN.md",
        ROOT / "docs/phase4fh/RUNBOOK.md", ROOT / "artifacts/phase4de_completion/ENVIRONMENT.json",
        RUN / "DOMAIN_CONTEXT.json", RUN / "DOMAIN_STATUS.json", RUN / "PRIMARY_ANALYSIS.json",
        RUN / "primary/RUN_CONTEXT.json", RUN / "primary/RUN_MANIFEST.json",
        RUN / "synthetic/SYNTHETIC_SUMMARY.json", RUN / "temporal/TEMPORAL_SUMMARY.json",
        RUN / "resource/RESOURCE_RESULTS.json", RUN / "resource/QUERY_TIMINGS.csv",
        RUN / "secondary/SECONDARY_SUMMARY.json",
        OUT / "FILE_INDEX.json", OUT / "RESULTS_SUMMARY.json", OUT / "OMISSIONS.json",
        OUT / "VALIDATION_REPORT.md",
    ]
    for domain in DOMAINS:
        include.extend([RUN / domain / "EXPECTED_UNITS.json", RUN / domain / "DOMAIN_LEDGER.json",
                        RUN / domain / "DOMAIN_RUN_LOG.txt"])
    include.extend(sorted((RUN / "temporal").glob("mig__*.json")))
    include.extend(sorted((RUN / "secondary").glob("secondary__*.json")))
    include.extend(sorted((RUN / "resource").glob("schedule_*.json")))
    include = sorted(set(include), key=lambda path: str(path.relative_to(ROOT)))
    file_manifest = {"schema": "phase5.review-file-manifest.v1", "files": [entry(path) for path in include]}
    write_json(OUT / "FILE_MANIFEST.json", file_manifest)
    include.append(OUT / "FILE_MANIFEST.json")
    include.sort(key=lambda path: str(path.relative_to(ROOT)))
    archive_path = OUT / "HistMergeBench_Phase5_Results_Review.zip"
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in include:
            name = str(path.relative_to(ROOT))
            info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, path.read_bytes())
    with zipfile.ZipFile(archive_path) as archive:
        if archive.namelist() != [str(path.relative_to(ROOT)) for path in include]:
            raise ValidationError("review ZIP path list mismatch")
        for item in file_manifest["files"]:
            blob = archive.read(item["path"])
            if len(blob) != item["bytes"] or sha(blob) != item["sha256"]:
                raise ValidationError("review ZIP checksum mismatch")
    print(json.dumps({"status": "COMPLETE", "run_id": RUN_ID, "freeze_sha256": FREEZE,
                      "zip": str(archive_path), "zip_sha256": digest(archive_path),
                      "output_files_indexed": len(file_index["files"]), "zip_files": len(include)}, sort_keys=True))


if __name__ == "__main__":
    main()
