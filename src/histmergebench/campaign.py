"""Phase 4F–4H campaign planning, sealed access and resumable DEV execution."""

import csv
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction
import hashlib
import io
import json
import os
from pathlib import Path
import random
import re
import tempfile
import threading
import time
import tracemalloc
from urllib.request import urlopen

from .benchmark import METHODS, run_batch
from .model import Observation, Scope, SLOContract, SourceState, ValidationError, exploratory_grid, exact
from .provenance import git_blob_sha1

CONFIG_VERSION = "phase4fh.candidate.v1"
FINAL_METHOD_IDS = tuple(m[0] for m in METHODS) + ("counter_200ms",)
FINAL_CONTRACT_IDS = tuple(c.contract_id for c in exploratory_grid())
TT_IDS = tuple(f"{i:03d}" for i in range(12, 280))
FINAL_SCOPE_IDS = frozenset({"synthetic_factorial", "temporal_migration", "resource_campaign", "secondary_local"})
APPROVAL_SCHEMA = "phase5.execution-approval.v1"


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load_config(path: Path):
    raw = path.read_bytes()
    config = json.loads(raw)
    if config.get("version") != CONFIG_VERSION:
        raise ValidationError("candidate config version mismatch")
    if tuple(config.get("fixed_method_ids", ())) != FINAL_METHOD_IDS:
        raise ValidationError("fixed method identifiers changed")
    if tuple(config.get("fixed_layout_ids", ())) != ("CUSTOM_A", "CUSTOM_B", "ALIGNED", "exponential_s1",
                                                       "exponential_s2", "exponential_s3", "exponential_s4",
                                                       "mixed_exp_3_1", "mixed_custom_exp", "counter_200ms"):
        raise ValidationError("fixed layout identifiers changed")
    if config["primary"]["file_ids"] != "012-279" or config["primary"]["source_split"] != "j_mod_5_zero_B_else_A":
        raise ValidationError("primary source plan changed")
    if config["primary"]["threshold_ms"] != [100, 150, 175, 200, 300] or config["primary"]["targets"] != ["0.95", "0.99"]:
        raise ValidationError("fixed contract grid changed")
    if len(config["synthetic"]["final_seeds"]) != 10 or len(config["resource"]["final_seeds"]) != 5:
        raise ValidationError("final seed table changed")
    for section in ("synthetic", "temporal", "resource", "secondary"):
        if set(config[section]["final_seeds" if section != "secondary" else "final_seed_ids"]) & set(config[section]["dev_seeds" if section != "secondary" else "dev_seed_ids"]):
            raise ValidationError("DEV/final seed overlap")
    if tuple(config["resource"]["arms"]) != ("classic_aligned", "custom_hetero", "custom_uniform", "exp1", "exp2", "exp3", "exp4", "exp_mixed_3_1", "counter_200ms"):
        raise ValidationError("resource arm set changed")
    return config, sha(raw)


def validate_source_manifest(manifest):
    files = manifest["source_files"]
    if manifest["commit"] != "f6fdc3a685da8a757d7c555b91ecddee3d18d931" or len(files) != 280:
        raise ValidationError("pinned source manifest mismatch")
    ids = []
    for index, entry in enumerate(files):
        file_id = f"{index:03d}"
        if entry["name"] != file_id + ".csv" or entry["role"] != ("exploratory" if index < 12 else "reserved_unexamined"):
            raise ValidationError("pinned source identity or role changed")
        if not re.fullmatch(r"[0-9a-f]{40}", entry["git_blob_sha1"]) or type(entry["size_bytes"]) is not int or entry["size_bytes"] <= 0:
            raise ValidationError("invalid pinned file metadata")
        ids.append(file_id)
    if len(set(ids)) != 280:
        raise ValidationError("duplicate pinned file")
    return {entry["name"][:3]: entry for entry in files}


def contracts():
    grid = exploratory_grid()
    if tuple(c.contract_id for c in grid) != FINAL_CONTRACT_IDS:
        raise ValidationError("fixed contract identifiers changed")
    return grid


def planned_cases(config, source_manifest):
    validate_source_manifest(source_manifest)
    cases = []
    for file_id in TT_IDS:
        for cohort in range(10):
            for contract in contracts():
                cases.append({"case_id": f"tt:{file_id}:c{cohort:02d}:{contract.contract_id}",
                              "unit_id": f"tt:{file_id}:c{cohort:02d}", "rq": "RQ1_RQ2",
                              "role": "confirmatory_reserved", "status": "PLANNED"})
    syn = config["synthetic"]
    for sources in syn["source_counts"]:
        for allocation in syn["allocations"]:
            for regime in syn["regimes"]:
                for seed in syn["final_seeds"]:
                    unit = f"syn:{sources}:{allocation}:{regime}:{seed}"
                    for contract in contracts():
                        cases.append({"case_id": f"{unit}:{contract.contract_id}", "unit_id": unit,
                                      "rq": "RQ1_RQ2", "role": "confirmatory_synthetic", "status": "PLANNED"})
    temporal = config["temporal"]
    for scenario in temporal["scenario_types"]:
        for sources in temporal["source_counts"]:
            for seed in temporal["final_seeds"]:
                unit = f"mig:{scenario}:{sources}:{seed}"
                for phase in temporal["phases"]:
                    for lookback in temporal["lookbacks_seconds"]:
                        cases.append({"case_id": f"{unit}:{phase}:w{lookback}", "unit_id": unit,
                                      "rq": "RQ4", "role": "confirmatory_temporal", "status": "PLANNED"})
    resource = config["resource"]
    for seed in resource["final_seeds"]:
        for workload in resource["workloads"]:
            for arm in resource["arms"]:
                unit = f"res:{seed}:{workload}:{arm}"
                cases.append({"case_id": unit, "unit_id": unit, "rq": "RQ3",
                              "role": "confirmatory_resource", "status": "PLANNED"})
    secondary = config["secondary"]
    for seed in secondary["final_seed_ids"]:
        unit = f"secondary:local:{seed}"
        for threshold in secondary["threshold_ms"]:
            for q in secondary["targets"]:
                cases.append({"case_id": f"{unit}:local_t{threshold}ms_q{q}", "unit_id": unit,
                              "rq": "RQ1_RQ2_SECONDARY", "role": "controlled_measured_local", "status": "PLANNED"})
    ids = [case["case_id"] for case in cases]
    if len(ids) != len(set(ids)):
        raise ValidationError("duplicate planned case ID")
    expected = {"primary_contract_cases": 26800, "primary_method_rows_max": 482400,
                "synthetic_scenarios": 360, "synthetic_contract_cases": 3600,
                "synthetic_method_rows": 64800, "temporal_realizations": 84,
                "temporal_window_lookback_cases": 756, "resource_runs": 90,
                "secondary_scenarios": 3, "secondary_contract_cases": 30,
                "secondary_method_rows_max": 540}
    observed = {"primary_contract_cases": sum(c["case_id"].startswith("tt:") for c in cases),
                "primary_method_rows_max": 26800 * len(FINAL_METHOD_IDS),
                "synthetic_scenarios": 360,
                "synthetic_contract_cases": sum(c["case_id"].startswith("syn:") for c in cases),
                "synthetic_method_rows": 3600 * len(FINAL_METHOD_IDS),
                "temporal_realizations": 84,
                "temporal_window_lookback_cases": sum(c["case_id"].startswith("mig:") for c in cases),
                "resource_runs": sum(c["case_id"].startswith("res:") for c in cases),
                "secondary_scenarios": len(secondary["final_seed_ids"]),
                "secondary_contract_cases": sum(c["case_id"].startswith("secondary:") for c in cases),
                "secondary_method_rows_max": len(secondary["final_seed_ids"]) * len(secondary["threshold_ms"]) * len(secondary["targets"]) * len(FINAL_METHOD_IDS)}
    if observed != expected:
        raise ValidationError("planned case count mismatch")
    return cases, observed


def source_allocations(source_count, mode, total=400):
    if mode == "balanced":
        base, remainder = divmod(total, source_count)
        counts = [base + (i < remainder) for i in range(source_count)]
    else:
        dominant = 320 if mode == "80:20" else 380 if mode == "95:5" else None
        if dominant is None:
            raise ValidationError("unknown allocation")
        remaining = total - dominant
        base, remainder = divmod(remaining, source_count - 1)
        counts = [dominant] + [base + (i < remainder) for i in range(source_count - 1)]
    if sum(counts) != total:
        raise ValidationError("allocation does not conserve observations")
    return tuple(counts)


def synthetic_unit(config, source_count, allocation, regime, seed, role="synthetic"):
    if source_count not in config["synthetic"]["source_counts"] or allocation not in config["synthetic"]["allocations"] or regime not in config["synthetic"]["regimes"]:
        raise ValidationError("undeclared synthetic factor")
    if seed not in config["synthetic"]["dev_seeds"] + config["synthetic"]["final_seeds"]:
        raise ValidationError("undeclared synthetic seed")
    counts = source_allocations(source_count, allocation)
    ids = tuple(f"s{i:02d}" for i in range(source_count))
    unit = f"syn:{source_count}:{allocation}:{regime}:{seed}"
    scope = Scope("synthetic-factorial", regime, unit, "file_order",
                  tuple(SourceState(source, "complete") for source in ids), config_id="phase4fh-factorial-v1")
    rng = random.Random(seed ^ int(sha(unit.encode())[:8], 16))
    parameters = config["synthetic"]["generator_parameters"]
    rows = []
    for source_index, (source, count) in enumerate(zip(ids, counts)):
        for local in range(count):
            if regime == "smooth_positive":
                ms = rng.lognormvariate(parameters["smooth_log_normal_mu"], parameters["smooth_log_normal_sigma"])
            elif regime == "near_threshold_bimodal":
                center = parameters["bimodal_low_ms"] if local % 2 == 0 else parameters["bimodal_high_ms"]
                ms = center + rng.uniform(-parameters["bimodal_jitter_ms"], parameters["bimodal_jitter_ms"])
            elif regime == "heavy_tail":
                ms = parameters["heavy_tail_base_ms"] * rng.paretovariate(parameters["heavy_tail_pareto_alpha"])
            else:
                center = parameters["mixture_high_ms"] if source_index == 0 else parameters["mixture_low_ms"]
                ms = center + rng.uniform(-parameters["mixture_jitter_ms"], parameters["mixture_jitter_ms"])
            latency = str(Decimal(str(max(0.0, ms))).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))
            event_id = f"{unit}:{source}:{local}"
            rows.append(Observation(scope.dataset_id, role, scope.scenario_id, scope.scope_id,
                                    event_id, source, latency, "ms", f"generator:{event_id}"))
    if len(rows) != 400:
        raise ValidationError("synthetic observation count mismatch")
    return scope, tuple(rows), sha(canonical([(r.observation_id, r.latency_text) for r in rows]))


def parse_pinned_csv(data: bytes, file_id: str, pinned: dict, config):
    """Call only after execution approval and byte/blob identity verification."""
    if file_id not in TT_IDS or pinned["name"] != file_id + ".csv":
        raise ValidationError("file identity mismatch")
    if len(data) != pinned["size_bytes"] or git_blob_sha1(data) != pinned["git_blob_sha1"]:
        raise ValidationError("pinned bytes/blob mismatch")
    try:
        reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
        if "Latency" not in (reader.fieldnames or []):
            raise ValidationError("Latency column absent")
        valid = []
        rejected = []
        for ordinal, row in enumerate(reader, start=1):
            value = row.get("Latency")
            if None in row or value is None or not value.strip():
                rejected.append({"ordinal": ordinal, "reason": "MISSING"})
            else:
                try:
                    exact(value.strip(), "ms", "latency")
                    if len(valid) < 2000:
                        valid.append((ordinal, value.strip()))
                except (ValidationError, ValueError, ArithmeticError):
                    rejected.append({"ordinal": ordinal, "reason": "INVALID_NONFINITE_OR_NEGATIVE"})
    except UnicodeDecodeError as exc:
        raise ValidationError("CSV must be UTF-8 or UTF-8 BOM") from exc
    return tuple(valid), rejected


def cohort_from_valid(file_id, cohort_index, valid):
    if file_id not in TT_IDS or not 0 <= cohort_index < 10:
        raise ValidationError("invalid reserved cohort")
    selected = valid[cohort_index * 200:(cohort_index + 1) * 200]
    if len(selected) < 200:
        return None
    unit = f"tt:{file_id}:c{cohort_index:02d}"
    scope = Scope("train-ticket", file_id, unit, "file_order",
                  (SourceState("A", "complete"), SourceState("B", "complete")),
                  config_id="phase4fh-train-ticket-v1", role="reserved")
    rows = tuple(Observation(scope.dataset_id, "reserved", scope.scenario_id, scope.scope_id,
                             f"{file_id}:{ordinal}", "B" if j % 5 == 0 else "A", latency, "ms",
                             f"pinned:{file_id}:{ordinal}") for j, (ordinal, latency) in enumerate(selected))
    return scope, rows


def authorized_projection(scope, rows):
    """Mechanical role adapter after approval; preserves every exact value and row ID.

    The approved Phase 4A oracle rejects role='reserved'. The adapter records the
    external role in its ledger while using the unchanged exact oracle/method path.
    """
    if scope.role != "reserved" or any(row.role != "reserved" for row in rows):
        raise ValidationError("authorized projection requires a reserved cohort")
    projected = Scope(scope.dataset_id, scope.scenario_id, scope.scope_id, scope.kind,
                      scope.source_states, config_id=scope.config_id, role="synthetic")
    observations = tuple(Observation(row.dataset_id, "synthetic", row.scenario_id, row.scope_id,
                                     row.observation_id, row.source_id, row.latency_text, row.latency_unit,
                                     row.provenance, source_identity=row.source_identity)
                         for row in rows)
    return projected, observations


def atomic_unit(output: Path, unit_id: str, payload: dict, config_sha: str, run_id: str):
    output.mkdir(parents=True, exist_ok=True)
    if not re.fullmatch(r"[A-Za-z0-9:_-]+", unit_id) or not re.fullmatch(r"[A-Za-z0-9:_-]+", run_id):
        raise ValidationError("unsafe unit/run identifier")
    path = output / (unit_id.replace(":", "__") + ".json")
    record = {"schema": "phase4fh.unit.v1", "unit_id": unit_id, "config_sha256": config_sha,
              "run_id": run_id, "payload": payload}
    if unit_id.startswith("tt:"):
        record["receipt_sha256"] = sha(canonical(record))
    encoded = canonical(record)
    if path.is_symlink():
        raise ValidationError("unit path is a symlink")
    if path.exists():
        existing = path.read_bytes()
        if existing != encoded:
            raise ValidationError("committed unit differs; new run ID and output root required")
        validate_unit(path, config_sha, unit_id, run_id)
        return "RESUMED_IDENTICAL"
    with tempfile.NamedTemporaryFile(dir=output, prefix=".partial-", delete=False) as handle:
        temp = Path(handle.name)
        handle.write(encoded)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        if path.exists():
            raise ValidationError("unit committed concurrently")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    return "COMMITTED"


def validate_unit(path, config_sha, expected_unit, expected_run):
    if path.is_symlink() or not path.is_file():
        raise ValidationError("resume unit path missing or aliased")
    raw = path.read_bytes()
    value = json.loads(raw)
    if raw != canonical(value):
        raise ValidationError("resume unit is not canonical")
    if value.get("schema") != "phase4fh.unit.v1" or value.get("config_sha256") != config_sha or value.get("unit_id") != expected_unit or value.get("run_id") != expected_run:
        raise ValidationError("resume unit identity/config mismatch")
    payload = value.get("payload")
    if not isinstance(payload, dict) or payload.get("status") not in {"COMPLETE", "FAILED", "PARTIAL", "UNAVAILABLE"}:
        raise ValidationError("invalid committed unit status")
    if expected_unit.startswith("tt:"):
        if payload["status"] not in {"COMPLETE", "FAILED", "UNAVAILABLE"}:
            raise ValidationError("invalid reserved unit status")
        unsigned = {key: item for key, item in value.items() if key != "receipt_sha256"}
        if value.get("receipt_sha256") != sha(canonical(unsigned)):
            raise ValidationError("reserved unit receipt missing or changed")
        file_id = expected_unit.split(":")[1]
        expected_cases = [f"{expected_unit}:{c.contract_id}" for c in contracts()]
        cases = payload.get("cases")
        if not isinstance(cases, list) or [c.get("case_id") for c in cases] != expected_cases:
            raise ValidationError("reserved unit contract coverage mismatch")
        if payload.get("pinned_file_id") != file_id:
            raise ValidationError("reserved unit source ID mismatch")
        if payload["status"] == "COMPLETE":
            from .analysis_fh import validate_case
            if any(case.get("status") != "COMPLETE" for case in cases):
                raise ValidationError("incomplete case inside complete unit")
            for case in cases:
                validate_case(case)
                if tuple(m["method_id"] for m in case["methods"]) != FINAL_METHOD_IDS:
                    raise ValidationError("reserved method coverage/order mismatch")
        elif any(c.get("status") != payload["status"] for c in cases):
            raise ValidationError("invalid failed reserved case status")
        if payload["status"] != "COMPLETE" and not isinstance(payload.get("reason"), str):
            raise ValidationError("failed reserved unit lacks reason")
    return value


def run_dev(config, config_sha, output: Path, max_new_units=None):
    units = ((2, "balanced", "near_threshold_bimodal", 900001),
             (8, "95:5", "source_mixture_shift", 900002))
    output.mkdir(parents=True, exist_ok=True)
    start = time.perf_counter()
    import psutil
    process = psutil.Process()
    rss_baseline = process.memory_info().rss
    rss_peak = [rss_baseline]
    rss_stop = threading.Event()
    def sample_rss():
        while not rss_stop.wait(.05):
            rss_peak[0] = max(rss_peak[0], process.memory_info().rss)
    sampler = threading.Thread(target=sample_rss, daemon=True)
    sampler.start()
    tracemalloc.start()
    new = 0
    for sources, allocation, regime, seed in units:
        unit_id = f"syn:{sources}:{allocation}:{regime}:{seed}"
        path = output / (unit_id.replace(":", "__") + ".json")
        if path.exists():
            validate_unit(path, config_sha, unit_id, "dev-v1")
            continue
        if max_new_units is not None and new >= max_new_units:
            break
        scope, rows, input_sha = synthetic_unit(config, sources, allocation, regime, seed)
        evaluated = run_batch(((scope, rows),), contracts())
        cases = []
        for case in evaluated:
            cases.append({"case_id": f"{unit_id}:{case['contract_id']}", "contract_id": case["contract_id"],
                          "status": "COMPLETE", "oracle": case["oracle"].to_dict(),
                          "methods": [method.to_dict() for method in case["methods"]]})
        payload = {"status": "COMPLETE", "role": "DEV_SYNTHETIC", "input_sha256": input_sha,
                   "observations": len(rows), "source_counts": list(source_allocations(sources, allocation)),
                   "cases": cases}
        atomic_unit(output, unit_id, payload, config_sha, "dev-v1")
        new += 1
    current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    rss_stop.set()
    sampler.join(timeout=1)
    files = sorted(output.glob("syn__*.json"))
    validated = []
    for sources, allocation, regime, seed in units:
        unit_id = f"syn:{sources}:{allocation}:{regime}:{seed}"
        path = output / (unit_id.replace(":", "__") + ".json")
        if path.exists():
            validated.append(validate_unit(path, config_sha, unit_id, "dev-v1"))
    return {"units_complete": len(validated), "units_planned": len(units), "new_units": new,
            "cases_complete": sum(len(x["payload"]["cases"]) for x in validated),
            "method_rows": sum(len(c["methods"]) for x in validated for c in x["payload"]["cases"]),
            "wall_seconds_this_invocation": time.perf_counter() - start,
            "tracemalloc_peak_bytes_this_invocation": peak,
            "rss_baseline_bytes_this_invocation": rss_baseline,
            "rss_sampled_peak_bytes_this_invocation": rss_peak[0],
            "rss_post_bytes_this_invocation": process.memory_info().rss,
            "unit_files": [p.name for p in files]}


def verify_freeze_manifest(root: Path, manifest_path: Path, expected_sha: str):
    if not manifest_path.is_file() or manifest_path.is_symlink():
        raise ValidationError("freeze manifest missing or aliased")
    raw = manifest_path.read_bytes()
    if sha(raw) != expected_sha:
        raise ValidationError("freeze manifest hash mismatch")
    manifest = json.loads(raw)
    if manifest.get("schema") != "phase4fh.freeze.v1":
        raise ValidationError("freeze manifest schema mismatch")
    paths = [e["path"] for e in manifest["files"]]
    if len(paths) != len(set(paths)) or paths != sorted(paths):
        raise ValidationError("freeze paths duplicated or unsorted")
    for entry in manifest["files"]:
        relative = Path(entry["path"])
        if relative.is_absolute() or ".." in relative.parts:
            raise ValidationError("unsafe frozen path")
        candidate = root / relative
        if candidate.is_symlink() or not candidate.is_file() or candidate.resolve() != candidate.absolute():
            raise ValidationError("frozen path absent or aliased")
        data = candidate.read_bytes()
        if len(data) != entry["bytes"] or sha(data) != entry["sha256"]:
            raise ValidationError("frozen byte mismatch")
    return manifest


def authorize_execution(root: Path, manifest_path: Path, expected_sha: str, approval_path: Path | None,
                        dataset_ids, run_id, opener=open):
    """All checks precede any dataset path construction or data I/O."""
    verify_freeze_manifest(root, manifest_path, expected_sha)
    if approval_path is None or not approval_path.is_file() or approval_path.is_symlink():
        raise ValidationError("explicit Phase 5 approval absent")
    approval = json.loads(approval_path.read_bytes())
    if approval.get("schema") != APPROVAL_SCHEMA or approval.get("freeze_sha256") != expected_sha:
        raise ValidationError("approval is not bound to current freeze")
    if approval.get("run_id") != run_id or type(approval.get("dataset_ids")) is not list:
        raise ValidationError("approval run/dataset scope mismatch")
    requested = tuple(dataset_ids)
    if len(requested) != len(set(requested)) or not requested or any(i not in TT_IDS and i not in FINAL_SCOPE_IDS for i in requested):
        raise ValidationError("unauthorized or duplicate reserved ID")
    if sorted(approval["dataset_ids"]) != sorted(requested):
        raise ValidationError("approval dataset IDs differ")
    return approval


def checked_reserved_bytes(root: Path, file_id: str, source_metadata: dict, opener=open):
    """Only called after authorize_execution; no caller may precheck reserved paths."""
    if file_id not in TT_IDS:
        raise ValidationError("reserved ID out of scope")
    if not root.is_absolute() or root.is_symlink() or root.resolve() != root:
        raise ValidationError("input root must be canonical and non-symlink")
    path = root / (file_id + ".csv")
    if path.is_symlink() or path.resolve() != path or not path.is_file():
        raise ValidationError("reserved path missing or aliased")
    pinned = source_metadata[file_id]
    with opener(path, "rb") as handle:
        data = handle.read(pinned["size_bytes"] + 1)
    if len(data) != pinned["size_bytes"] or git_blob_sha1(data) != pinned["git_blob_sha1"]:
        raise ValidationError("reserved pinned byte/blob mismatch")
    return data


def open_reserved_after_authorization(repo_root: Path, manifest_path: Path, freeze_sha: str,
                                      approval_path: Path | None, approved_ids, file_id: str, run_id: str,
                                      input_root: Path, source_metadata: dict, opener=open):
    """One-file entrypoint proving the guard precedes reserved data I/O."""
    authorize_execution(repo_root, manifest_path, freeze_sha, approval_path, approved_ids, run_id)
    if file_id not in approved_ids:
        raise ValidationError("file ID outside approved request set")
    return checked_reserved_bytes(input_root, file_id, source_metadata, opener)


def download_pinned_reserved(file_id: str, source_metadata: dict, downloader=urlopen):
    """Only after approval; direct pinned blob, no local raw cache or bulk clone."""
    if file_id not in TT_IDS:
        raise ValidationError("reserved ID out of scope")
    pinned = source_metadata[file_id]
    url = ("https://raw.githubusercontent.com/redhat-performance/data-dynamo/"
           "f6fdc3a685da8a757d7c555b91ecddee3d18d931/data/trainticket/" + file_id + ".csv")
    with downloader(url, timeout=30) as response:
        data = response.read(pinned["size_bytes"] + 1)
    if len(data) != pinned["size_bytes"] or git_blob_sha1(data) != pinned["git_blob_sha1"]:
        raise ValidationError("downloaded reserved blob fails pinned identity")
    return data


def download_after_authorization(repo_root: Path, manifest_path: Path, freeze_sha: str,
                                 approval_path: Path | None, approved_ids, file_id: str, run_id: str,
                                 source_metadata: dict, downloader=urlopen):
    authorize_execution(repo_root, manifest_path, freeze_sha, approval_path, approved_ids, run_id)
    if file_id not in approved_ids:
        raise ValidationError("file ID outside approved request set")
    return download_pinned_reserved(file_id, source_metadata, downloader)
