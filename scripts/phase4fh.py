"""Candidate 4F–4H workflow; execute fails closed without later Phase 5 approval."""

import argparse
import csv
import json
import os
from pathlib import Path
import platform
import sys
import time
import tempfile
from urllib.error import HTTPError, URLError

from histmergebench.analysis_fh import bootstrap_cluster, paired_scenario_effect, paired_sign_flip, power_sensitivity, secondary_endpoints
from histmergebench.benchmark import run_batch
from histmergebench.campaign import (atomic_unit, authorize_execution, authorized_projection,
    checked_reserved_bytes, download_pinned_reserved, cohort_from_valid, contracts, load_config, parse_pinned_csv,
    planned_cases, run_dev, sha, synthetic_unit, validate_source_manifest, verify_freeze_manifest,
    validate_unit, TT_IDS, FINAL_METHOD_IDS)
from histmergebench.model import ValidationError
from histmergebench.resource_fh import summarize_approved_smoke
from histmergebench.secondary_service import calibration
from histmergebench.temporal_fh import realization

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / "artifacts/phase4fh"
CONFIG = ROOT / "configs/phase4fh/candidate_v1.json"
SOURCE = ART / "SOURCE_MANIFEST.json"


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".partial-", delete=False) as handle:
        temporary = Path(handle.name)
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def inputs():
    config, config_sha = load_config(CONFIG)
    manifest = json.loads(SOURCE.read_bytes())
    validate_source_manifest(manifest)
    return config, config_sha, manifest


def plan():
    config, config_sha, source = inputs()
    cases, counts = planned_cases(config, source)
    result = {"schema": "phase4fh.execution-plan.v1", "config_sha256": config_sha,
              "source_manifest_sha256": sha(SOURCE.read_bytes()),
              "method_ids": [m.method_id for m in run_batch(*_one_case(config))[0]["methods"]],
              "contract_ids": [c.contract_id for c in contracts()],
              "counts": counts, "cases": cases,
              "optional_exploratory_parity": "SKIPPED_NO_RAW_ACCESS",
              "final_execution_status": "NOT_AUTHORIZED"}
    dump(ART / "EXECUTION_PLAN.json", result)
    return result


def _one_case(config):
    scope, rows, _ = synthetic_unit(config, 2, "balanced", "smooth_positive", 900001)
    return (((scope, rows),), contracts()[:1])


def validate(freeze=False):
    config, config_sha, source = inputs()
    expected, counts = planned_cases(config, source)
    current = json.loads((ART / "EXECUTION_PLAN.json").read_bytes())
    if current["config_sha256"] != config_sha or current["source_manifest_sha256"] != sha(SOURCE.read_bytes()) or current["counts"] != counts:
        raise ValidationError("execution plan provenance mismatch")
    if current["cases"] != expected or current["contract_ids"] != [c.contract_id for c in contracts()] or current["method_ids"] != list(FINAL_METHOD_IDS):
        raise ValidationError("execution plan content changed")
    if freeze:
        freeze_sha = (ART / "FREEZE_MANIFEST.sha256").read_text().strip()
        verify_freeze_manifest(ROOT, ART / "FREEZE_MANIFEST.json", freeze_sha)
    return {"validated_cases": len(expected), "config_sha256": config_sha, "freeze_verified": freeze}


def dry_run():
    config, config_sha, _ = inputs()
    first = run_dev(config, config_sha, ART / "dev_units", max_new_units=1)
    interrupted_path = ART / "DEV_INTERRUPTION.json"
    if first["units_complete"] == 1:
        dump(interrupted_path, first)
    elif not interrupted_path.is_file() or json.loads(interrupted_path.read_bytes())["units_complete"] != 1:
        raise ValidationError("DEV interruption fixture did not checkpoint one unit")
    first = json.loads(interrupted_path.read_bytes())
    second = run_dev(config, config_sha, ART / "dev_units")
    if second["units_complete"] != 2 or second["cases_complete"] != 20 or second["method_rows"] != 360:
        raise ValidationError("DEV resume failed")
    unit_files = sorted((ART / "dev_units").glob("*.json"))
    cases = [case for file in unit_files for case in json.loads(file.read_bytes())["payload"]["cases"]]
    paired = paired_scenario_effect(cases, expected_per_scenario=10)
    effects = [row["effect"] for row in paired["scenario_rows"] if row["effect"] is not None]
    analysis = {"paired": paired, "secondary": secondary_endpoints(cases),
                "bootstrap_dev_1000": bootstrap_cluster(effects, draws=1000),
                "sign_flip_dev_1000": paired_sign_flip(effects, draws=1000),
                "status": "ARTIFICIAL_DEV_ONLY_NO_FINAL_INFERENCE"}
    dump(ART / "DEV_ANALYSIS.json", analysis)
    temporal = realization(config, "same_label_switch", 930001, 2)
    if len(temporal["windows"]) != 9:
        raise ValidationError("temporal DEV window count mismatch")
    dump(ART / "TEMPORAL_DEV_PLAN.json", temporal)
    approved = json.loads((ROOT / "artifacts/phase4de_completion/resources/RESOURCE_RESULTS.json").read_bytes())
    accounting = summarize_approved_smoke(approved["runs"])
    dump(ART / "RESOURCE_ACCOUNTING_DEV.json", accounting)
    secondary = calibration(ART)
    dump(ART / "SECONDARY_CALIBRATION_DEV.json", secondary)
    power = power_sensitivity()
    dump(ART / "POWER_SENSITIVITY.json", power)
    summary = {"schema": "phase4fh.dev-summary.v1", "first_pass": first, "resumed_pass": second,
               "analysis_effect": paired["effect"], "temporal_windows_planned": 9,
               "resource_smoke_pairs_checked": accounting["pairs_checked"],
               "resource_smoke_unpaired": accounting["unpaired_pairs"],
               "secondary_calibration_status": secondary["status"],
               "optional_exploratory_parity": "SKIPPED_NO_RAW_ACCESS",
               "final_reserved_files_read": 0, "final_seeds_executed": 0}
    dump(ART / "DEV_SUMMARY.json", summary)
    dump(ART / "DEV_LEDGER.json", {"units": [json.loads(path.read_bytes()) for path in unit_files],
                                    "status": "COMPLETE_DEV_ONLY"})
    return summary


def acquire_primary_file(file_id, source, config, fetch):
    """In-memory acquisition after caller approval; fetch may be artificial in tests."""
    for attempt in range(3):
        try:
            data = fetch(file_id, source)
            break
        except (HTTPError, URLError, TimeoutError, ConnectionError) as exc:
            if attempt == 2:
                return None, None, ("FAILED", "TRANSIENT_TRANSPORT_EXHAUSTED", type(exc).__name__)
        except (ValidationError, OSError) as exc:
            return None, None, ("FAILED", "PINNED_INPUT_OR_ACQUISITION", type(exc).__name__)
    try:
        valid, rejected = parse_pinned_csv(data, file_id, source[file_id], config)
    except (ValidationError, UnicodeError, csv.Error) as exc:
        return None, None, ("FAILED", "INVALID_INPUT_SCHEMA", type(exc).__name__)
    return valid, rejected, None


def execute(args):
    """Future command only; this task creates no approval and never invokes it."""
    config, config_sha, manifest = inputs()
    freeze_sha = (ART / "FREEZE_MANIFEST.sha256").read_text().strip()
    requested = tuple(args.file_ids.split(","))
    if requested != TT_IDS:
        raise ValidationError("confirmatory primary requires all 268 ordered file IDs")
    validate(freeze=True)
    authorize_execution(ROOT, ART / "FREEZE_MANIFEST.json", freeze_sha,
                        args.approval, requested, args.run_id)
    source = validate_source_manifest(manifest)
    output = args.output
    if output is None or not output.is_absolute() or output.is_symlink() or output.resolve() != output:
        raise ValidationError("execute requires a canonical absolute output root")
    context = {"schema": "phase4fh.run-context.v1", "run_id": args.run_id,
               "config_sha256": config_sha, "freeze_sha256": freeze_sha,
               "approved_file_ids": list(requested)}
    if output.exists():
        path = output / "RUN_CONTEXT.json"
        if not path.exists() and {p.name for p in output.iterdir()} == {"EXPECTED_UNITS.json"}:
            dump(path, context)
        elif path.is_symlink() or not path.is_file() or json.loads(path.read_bytes()) != context:
            raise ValidationError("resume output context differs")
    else:
        output.mkdir(parents=True)
        dump(output / "RUN_CONTEXT.json", context)
    for file_id in requested:
        unit_ids = [f"tt:{file_id}:c{i:02d}" for i in range(10)]
        unit_paths = [output / (unit_id.replace(":", "__") + ".json") for unit_id in unit_ids]
        committed = [validate_unit(path, config_sha, unit_id, args.run_id) if path.exists() or path.is_symlink() else None
                     for unit_id, path in zip(unit_ids, unit_paths)]
        if all(committed):
            continue
        fetch = (lambda key, metadata: checked_reserved_bytes(args.input_root, key, metadata)
                 if args.input_root is not None else download_pinned_reserved(key, metadata))
        valid, rejected, failure = acquire_primary_file(file_id, source, config, fetch)
        for cohort_index in range(10):
            unit_id = unit_ids[cohort_index]
            if committed[cohort_index] is not None:
                continue
            if failure is not None:
                status, reason, error_type = failure
                payload = {"status": status, "role": "reserved_source", "pinned_file_id": file_id,
                           "reason": reason, "error_type": error_type,
                           "cases": [{"case_id": f"{unit_id}:{contract.contract_id}", "status": status,
                                      "reason": reason} for contract in contracts()]}
            else:
                prepared = cohort_from_valid(file_id, cohort_index, valid)
                if prepared is None:
                    status = "UNAVAILABLE"
                    payload = {"status": status, "role": "reserved_source", "pinned_file_id": file_id,
                               "reason": "FEWER_THAN_200_VALID_ROWS",
                               "cases": [{"case_id": f"{unit_id}:{contract.contract_id}", "status": status,
                                          "reason": "FEWER_THAN_200_VALID_ROWS"} for contract in contracts()]}
                else:
                    scope, rows = authorized_projection(*prepared)
                    evaluated = run_batch(((scope, rows),), contracts())
                    payload = {"status": "COMPLETE", "role": "reserved_source_via_authorized_projection",
                               "projection_note": "Internal compatibility role only; external pinned file-order cohort",
                               "pinned_file_id": file_id, "observations": len(rows),
                               "rejected_row_ordinals": rejected,
                               "cases": [{"case_id": f"{unit_id}:{c['contract_id']}", "status": "COMPLETE",
                                          "oracle": c["oracle"].to_dict(),
                                          "methods": [m.to_dict() for m in c["methods"]]} for c in evaluated]}
            atomic_unit(output, unit_id, payload, config_sha, args.run_id)
            validate_unit(unit_paths[cohort_index], config_sha, unit_id, args.run_id)
    units = []
    status_counts = {"COMPLETE": 0, "FAILED": 0, "UNAVAILABLE": 0}
    actual_method_rows = 0
    for file_id in requested:
        for cohort_index in range(10):
            path = output / (f"tt:{file_id}:c{cohort_index:02d}".replace(":", "__") + ".json")
            if not path.is_file():
                raise ValidationError("run unit missing before manifest commit")
            record = validate_unit(path, config_sha, f"tt:{file_id}:c{cohort_index:02d}", args.run_id)
            unit_status = record["payload"]["status"]
            status_counts[unit_status] += 1
            actual_method_rows += sum(len(c.get("methods", [])) for c in record["payload"]["cases"])
            units.append({"path": path.name, "unit_id": record["unit_id"], "status": unit_status,
                          "sha256": sha(path.read_bytes()), "bytes": path.stat().st_size})
    run_manifest = {"schema": "phase4fh.run-manifest.v1",
                    "status": "COMPLETE" if status_counts["COMPLETE"] == 2680 else "ACCOUNTED_WITH_MISSING",
                    "run_id": args.run_id, "freeze_sha256": freeze_sha, "config_sha256": config_sha,
                    "expected_file_ids": list(TT_IDS), "expected_cases": 26800,
                    "planned_method_rows_max": 26800 * len(FINAL_METHOD_IDS),
                    "actual_method_rows": actual_method_rows, "unit_status_counts": status_counts, "units": units}
    manifest_path = output / "RUN_MANIFEST.json"
    if manifest_path.is_symlink() or manifest_path.exists() and json.loads(manifest_path.read_bytes()) != run_manifest:
        raise ValidationError("committed run manifest changed")
    dump(manifest_path, run_manifest)
    print(json.dumps({"status": run_manifest["status"], "approved_file_ids": requested, "output": str(output)}, sort_keys=True))


def analyze(args):
    if args.input is None or not args.input.is_dir():
        raise ValidationError("analyze requires completed manifest/output directory")
    manifest_path = args.input / "RUN_MANIFEST.json"
    if not manifest_path.is_file():
        raise ValidationError("completed run manifest required")
    run_manifest = json.loads(manifest_path.read_bytes())
    if run_manifest.get("status") not in {"COMPLETE", "ACCOUNTED_WITH_MISSING"} or run_manifest.get("freeze_sha256") != (ART / "FREEZE_MANIFEST.sha256").read_text().strip():
        raise ValidationError("run manifest incomplete or unbound")
    if run_manifest.get("expected_file_ids") != list(TT_IDS) or len(run_manifest.get("units", [])) != 2680:
        raise ValidationError("run manifest universe incomplete")
    config, config_sha, _ = inputs()
    if run_manifest.get("config_sha256") != config_sha:
        raise ValidationError("run manifest config mismatch")
    cases = []
    statuses = {"COMPLETE": 0, "FAILED": 0, "UNAVAILABLE": 0}
    method_rows = 0
    for index, entry in enumerate(run_manifest["units"]):
        expected_unit = f"tt:{TT_IDS[index // 10]}:c{index % 10:02d}"
        expected_name = expected_unit.replace(":", "__") + ".json"
        if entry.get("path") != expected_name or entry.get("unit_id") != expected_unit:
            raise ValidationError("run manifest path or unit order mismatch")
        path = args.input / entry["path"]
        if path.is_symlink() or path.stat().st_size != entry["bytes"] or sha(path.read_bytes()) != entry["sha256"]:
            raise ValidationError("run unit hash mismatch")
        record = validate_unit(path, config_sha, expected_unit, run_manifest["run_id"])
        if record["payload"]["status"] != entry["status"]:
            raise ValidationError("run unit status mismatch")
        statuses[entry["status"]] += 1
        method_rows += sum(len(c.get("methods", [])) for c in record["payload"]["cases"])
        cases.extend(record["payload"]["cases"])
    if statuses != run_manifest.get("unit_status_counts") or method_rows != run_manifest.get("actual_method_rows"):
        raise ValidationError("run manifest accounting mismatch")
    result = paired_scenario_effect(cases, expected_scenarios=TT_IDS)
    effects = [row["effect"] for row in result["scenario_rows"] if row["effect"] is not None]
    output = {"primary": result,
              "primary_bootstrap_10000": bootstrap_cluster(effects) if effects else None,
              "primary_sign_flip_10000": paired_sign_flip(effects) if effects else None,
              "secondary": secondary_endpoints(cases, expected_scenarios=TT_IDS),
              "domain": "Train-Ticket file-scenario clusters only"}
    print(json.dumps(output, sort_keys=True))


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "validate", "dry-run", "execute", "analyze"):
        sub.add_parser(name)
    execute_parser = sub.choices["execute"]
    sub.choices["validate"].add_argument("--plan-only", action="store_true",
                                         help="validate plan before creating a new candidate freeze")
    execute_parser.add_argument("--approval", type=Path)
    execute_parser.add_argument("--file-ids", required=True)
    execute_parser.add_argument("--run-id", required=True)
    execute_parser.add_argument("--input-root", type=Path,
                                help="Optional canonical directory of already verified pinned files; otherwise direct pinned download after approval")
    execute_parser.add_argument("--output", type=Path, required=True)
    sub.choices["analyze"].add_argument("--input", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "plan":
        result = plan()
        print(json.dumps(result["counts"], sort_keys=True))
    elif args.command == "validate":
        print(json.dumps(validate(freeze=(ART / "FREEZE_MANIFEST.json").exists() and not args.plan_only), sort_keys=True))
    elif args.command == "dry-run":
        print(json.dumps(dry_run(), sort_keys=True))
    elif args.command == "execute":
        execute(args)
    else:
        analyze(args)


if __name__ == "__main__":
    main()
