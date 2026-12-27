"""Future approved domain driver with hash-bound expected and actual unit ledgers."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from histmergebench.campaign import canonical, load_config, sha, validate_unit
from histmergebench.model import ValidationError
from scripts.preflight_phase5 import preflight
from scripts.phase4fh import ART, CONFIG, ROOT

DOMAINS = ("primary", "synthetic", "temporal", "resource", "secondary")
PREFIX = {"primary": "tt:", "synthetic": "syn:", "temporal": "mig:",
          "resource": "res:", "secondary": "secondary:"}


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    blob = canonical(value)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".partial-", delete=False) as handle:
        temporary = Path(handle.name)
        handle.write(blob)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def expected_domains(plan):
    """Derive ordered domain units and cases from the frozen execution plan."""
    result = {domain: {} for domain in DOMAINS}
    for case in plan["cases"]:
        unit = case["unit_id"]
        domain = next((name for name in DOMAINS if unit.startswith(PREFIX[name])), None)
        if domain is None or case["case_id"] in result[domain].setdefault(unit, []):
            raise ValidationError("invalid execution plan unit/case")
        result[domain][unit].append(case["case_id"])
    if {domain: len(units) for domain, units in result.items()} != {
        "primary": 2680, "synthetic": 360, "temporal": 84, "resource": 90, "secondary": 3}:
        raise ValidationError("execution plan domain unit counts changed")
    return result


def validate_domain(output, domain, expected, config_sha, run_id):
    """Return a reviewable ledger; reject malformed or altered commits."""
    unit_names = {unit.replace(":", "__") + ".json" for unit in expected}
    for path in output.glob("*.json") if output.exists() else ():
        if path.name.startswith(("tt__", "syn__", "mig__", "res__", "secondary__")) and path.name not in unit_names:
            raise ValidationError("unexpected domain unit path")
    units = []
    for unit, case_ids in expected.items():
        path = output / (unit.replace(":", "__") + ".json")
        if not path.exists() and not path.is_symlink():
            units.append({"unit_id": unit, "case_ids": case_ids, "status": "NOT_STARTED", "path": path.name})
            continue
        record = validate_unit(path, config_sha, unit, run_id)
        payload = record["payload"]
        if payload["status"] not in {"COMPLETE", "FAILED", "UNAVAILABLE"}:
            raise ValidationError("domain unit has unsupported status")
        actual = ([case["case_id"] for case in payload.get("cases", [])] if domain in {"primary", "synthetic", "secondary"}
                  else [window["case_id"] for window in payload.get("windows", [])] if domain == "temporal" else [unit])
        if actual != case_ids:
            raise ValidationError("domain case/window coverage mismatch")
        if domain in {"synthetic", "secondary"} and payload["status"] == "COMPLETE":
            from histmergebench.analysis_fh import validate_case
            from histmergebench.campaign import FINAL_METHOD_IDS
            for case in payload["cases"]:
                validate_case(case)
                if tuple(m["method_id"] for m in case["methods"]) != FINAL_METHOD_IDS:
                    raise ValidationError("domain method coverage mismatch")
        if domain in {"synthetic", "secondary"} and payload["status"] == "FAILED":
            if any(case.get("status") != "FAILED" for case in payload["cases"]):
                raise ValidationError("failed domain case status mismatch")
        if domain == "temporal" and (len(actual) != 9 or
                                     any(not isinstance(w.get("engine_status"), str) for w in payload["windows"])):
            raise ValidationError("temporal window status coverage mismatch")
        if domain == "resource":
            run = payload.get("run", {})
            _, seed, mode, arm = unit.split(":", 3)
            if run.get("seed") != int(seed) or run.get("workload_label") != mode or run.get("arm") != arm:
                raise ValidationError("resource run identity mismatch")
            if payload["status"] == "COMPLETE" and run.get("status") != "PASS":
                raise ValidationError("resource run status mismatch")
        blob = path.read_bytes()
        units.append({"unit_id": unit, "case_ids": case_ids, "status": payload["status"],
                      "path": path.name, "bytes": len(blob), "sha256": sha(blob)})
    counts = {status: sum(u["status"] == status for u in units)
              for status in ("COMPLETE", "FAILED", "UNAVAILABLE", "NOT_STARTED")}
    return {"schema": "phase5.domain-ledger.v1", "domain": domain, "run_id": run_id,
            "expected_units": len(expected), "expected_cases": sum(map(len, expected.values())),
            "status": "COMPLETE" if counts["COMPLETE"] == len(expected) else
                      "ACCOUNTED_WITH_MISSING" if counts["NOT_STARTED"] == 0 else "PARTIAL",
            "status_counts": counts, "units": units}


def run(run_id, approval_dir, output_root, prometheus, stores):
    guard = preflight(run_id, approval_dir, output_root)
    if not prometheus.is_absolute() or prometheus.is_symlink() or prometheus.resolve() != prometheus or not prometheus.is_file():
        raise ValidationError("pinned executable path is absent or aliased")
    approved_environment = json.loads((ROOT / "artifacts/phase4de_completion/ENVIRONMENT.json").read_bytes())
    if sha(prometheus.read_bytes()) != approved_environment["executables"]["prometheus"]["sha256"]:
        raise ValidationError("pinned executable digest mismatch")
    if not stores.is_absolute() or stores.is_symlink() or stores.resolve() != stores:
        raise ValidationError("store root must be canonical and absolute")
    if output_root.exists() and (output_root.is_symlink() or not output_root.is_dir()):
        raise ValidationError("output root is not a canonical directory")
    plan = json.loads((ART / "EXECUTION_PLAN.json").read_bytes())
    domains = expected_domains(plan)
    _, config_sha = load_config(CONFIG)
    output_root.mkdir(parents=True, exist_ok=True)
    context = {"schema": "phase5.driver-context.v1", "run_id": run_id,
               "freeze_sha256": guard["freeze_sha256"], "config_sha256": config_sha,
               "output_root": str(output_root), "store_root": str(stores)}
    context_path = output_root / "DOMAIN_CONTEXT.json"
    if context_path.exists():
        if context_path.is_symlink() or json.loads(context_path.read_bytes()) != context:
            raise ValidationError("domain context changed on resume")
    else:
        atomic_json(context_path, context)
    for domain, units in domains.items():
        expected_path = output_root / domain / "EXPECTED_UNITS.json"
        expected_record = {"schema": "phase5.expected-units.v1", "run_id": run_id,
                           "freeze_sha256": guard["freeze_sha256"], "config_sha256": config_sha,
                           "domain": domain, "units": units}
        if expected_path.exists():
            if expected_path.is_symlink() or expected_path.read_bytes() != canonical(expected_record):
                raise ValidationError("expected unit manifest changed")
        else:
            atomic_json(expected_path, expected_record)
    common = ["--run-id", run_id]
    commands = {
        "primary": ["scripts/phase4fh.py", "execute", "--approval", str(approval_dir / "primary.json"),
                    "--file-ids", ",".join(f"{i:03d}" for i in range(12, 280)), *common,
                    "--output", str(output_root / "primary")],
        "synthetic": ["scripts/run_phase4fh_synthetic.py", "--approval", str(approval_dir / "synthetic.json"),
                      *common, "--output", str(output_root / "synthetic")],
        "temporal": ["scripts/run_phase4fh_temporal.py", "--approval", str(approval_dir / "temporal.json"),
                     *common, "--prometheus", str(prometheus), "--stores", str(stores / "temporal"),
                     "--output", str(output_root / "temporal")],
        "resource": ["scripts/run_phase4fh_resources.py", "--approval", str(approval_dir / "resource.json"),
                     *common, "--prometheus", str(prometheus), "--stores", str(stores / "resource"),
                     "--output", str(output_root / "resource")],
        "secondary": ["scripts/run_phase4fh_secondary.py", "--approval", str(approval_dir / "secondary.json"),
                      *common, "--output", str(output_root / "secondary")],
    }
    summary = {"schema": "phase5.domains.v1", **context, "domains": {name: "NOT_STARTED" for name in DOMAINS}}
    summary_path = output_root / "DOMAIN_STATUS.json"
    if summary_path.exists():
        previous = json.loads(summary_path.read_bytes())
        if {key: previous[key] for key in context} != context:
            raise ValidationError("domain status context changed")
        summary = previous
    else:
        atomic_json(summary_path, summary)
    required_summaries = {"primary": "RUN_MANIFEST.json", "synthetic": "SYNTHETIC_SUMMARY.json",
                          "temporal": "TEMPORAL_SUMMARY.json", "resource": "RESOURCE_RESULTS.json",
                          "secondary": "SECONDARY_SUMMARY.json"}
    for domain in DOMAINS:
        directory = output_root / domain
        prior = validate_domain(directory, domain, domains[domain], config_sha, run_id)
        if prior["status"] in {"COMPLETE", "ACCOUNTED_WITH_MISSING"} and (directory / required_summaries[domain]).is_file():
            result = prior
            return_code = 0
        else:
            trial = subprocess.run([sys.executable, *commands[domain]], cwd=ROOT,
                                   env=dict(os.environ, PYTHONPATH=str(ROOT / "src") + ":" + str(ROOT)),
                                   capture_output=True, text=True)
            (directory / "DOMAIN_RUN_LOG.txt").write_text(trial.stdout + trial.stderr)
            return_code = trial.returncode
            result = validate_domain(directory, domain, domains[domain], config_sha, run_id)
        result["freeze_sha256"] = guard["freeze_sha256"]
        result["config_sha256"] = config_sha
        result["subprocess_exit_code"] = return_code
        atomic_json(directory / "DOMAIN_LEDGER.json", result)
        summary["domains"][domain] = result["status"]
        atomic_json(summary_path, summary)
        if result["status"] == "PARTIAL" or (return_code != 0 and result["status"] == "COMPLETE"):
            raise ValidationError("domain execution stopped without a fully accounted ledger")
    if summary["domains"]["primary"] in {"COMPLETE", "ACCOUNTED_WITH_MISSING"}:
        analysis = subprocess.run([sys.executable, "scripts/phase4fh.py", "analyze", "--input",
                                   str(output_root / "primary")], cwd=ROOT,
                                  env=dict(os.environ, PYTHONPATH=str(ROOT / "src") + ":" + str(ROOT)),
                                  capture_output=True, text=True)
        if analysis.returncode:
            raise ValidationError("primary analysis refused accounted ledger")
        atomic_json(output_root / "PRIMARY_ANALYSIS.json", json.loads(analysis.stdout))
    return summary


if __name__ == "__main__":
    if len(sys.argv) != 6:
        raise SystemExit("Usage: run_phase5_domains.py RUN_ID APPROVAL_DIR OUTPUT_ROOT PROMETHEUS STORE_ROOT")
    print(json.dumps(run(sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]), Path(sys.argv[5])), sort_keys=True))
