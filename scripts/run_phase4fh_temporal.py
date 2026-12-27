"""Future approved 84-realization live migration campaign with matched lookback truth."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
import time

from histmergebench.campaign import atomic_unit, authorize_execution, load_config, validate_unit
from histmergebench.engine import PrometheusServer
from histmergebench.histogram import CUSTOM_A, CUSTOM_B, encode_custom, encode_exponential
from histmergebench.model import Observation, Scope, SourceState, ValidationError
from histmergebench.remote_write import Series, labels, request_v2, snappy_block
from histmergebench.temporal_fh import CONTRACT, EVALUATION_ENDS, generated_events, realization, events_for_sample, sample_diagnostics
from scripts.run_phase4de_engine import query_record, numeric_auxiliary

ROOT = Path(__file__).resolve().parents[1]


def encoded_realization(config, plan, base_ms):
    scenario, seed, source_count = plan["scenario_id"], plan["seed"], plan["source_count"]
    events = generated_events(config, scenario, seed, source_count)
    metric = f"hmb_fh_{scenario}_{source_count}_{seed}"
    native = defaultdict(list)
    classic = defaultdict(list)
    for entry in plan["sample_schedule"]:
        source = entry["source_id"]
        at = entry["sample_second"]
        epoch = entry["label_epoch"]
        selected = events_for_sample(events, entry, scenario, config)
        scope = Scope("synthetic-temporal", scenario, f"{scenario}:{seed}:{source}:{at}:{epoch}",
                      "file_order", (SourceState(source, "complete"),), config_id="phase4fh-temporal-v1")
        rows = tuple(Observation(scope.dataset_id, "synthetic", scope.scenario_id, scope.scope_id,
                                 e.event_id, source, e.latency_text, e.latency_unit,
                                 f"temporal:{e.event_id}") for e in selected)
        family = entry["family"]
        if family.startswith("exp"):
            snapshot = encode_exponential(scope, source, rows, int(family[-1]), f"temporal:{scenario}:{seed}:{at}:{source}:{epoch}")
        else:
            snapshot = encode_custom(scope, source, rows, CUSTOM_B if family == "custom_reduced" else CUSTOM_A,
                                     f"temporal:{scenario}:{seed}:{at}:{source}:{epoch}")
        timestamp = base_ms + at * 1000
        if family == "classic":
            cumulative = snapshot.cumulative()
            for index, edge in enumerate(CUSTOM_A):
                classic[(source, epoch, "bucket", str(float(edge)))].append((timestamp, float(cumulative[index])))
            classic[(source, epoch, "bucket", "+Inf")].append((timestamp, float(snapshot.n)))
            classic[(source, epoch, "count", "")].append((timestamp, float(snapshot.n)))
        else:
            native[(source, epoch)].append((timestamp, snapshot))
    series = []
    for (source, epoch), snapshots in sorted(native.items()):
        series.append(Series(labels(__name__=metric, src=source, epoch=epoch),
                             histograms=tuple(snapshots), metric_type=3))
    for (source, epoch, kind, le), samples in sorted(classic.items()):
        labels_dict = {"__name__": metric + ("_bucket" if kind == "bucket" else "_count"),
                       "src": source, "epoch": epoch}
        if kind == "bucket":
            labels_dict["le"] = le
        series.append(Series(labels(**labels_dict), samples=tuple(samples), metric_type=1))
    return tuple(series), metric


def execute_one(server, config, plan, base_ms):
    series, metric = encoded_realization(config, plan, base_ms)
    raw = request_v2(series)
    compressed = snappy_block(raw)
    acceptance = server.write_v2(compressed, sum(len(s.histograms) for s in series),
                                 sum(len(s.samples) for s in series))
    events = generated_events(config, plan["scenario_id"], plan["seed"], plan["source_count"])
    windows = []
    for planned in plan["windows"]:
        end = planned["event_window"]["end_exclusive"]
        lookback = planned["lookback_seconds"]
        start = end - lookback
        at_ms = base_ms + end * 1000
        rate = f"rate({metric}[{lookback}s])"
        coverage_expr = f"histogram_count({rate})"
        numerator_expr = f"sum(histogram_fraction(-Inf, 0.2, {rate}) * histogram_count({rate}))"
        denominator_expr = f"sum(histogram_count({rate}))"
        expression = numerator_expr + " / " + denominator_expr
        if plan["scenario_id"] == "classic_native_coexist":
            bucket_rate = f'rate({metric}_bucket{{le="0.2"}}[{lookback}s])'
            classic_count_rate = f"rate({metric}_count[{lookback}s])"
            numerator_expr = f"sum({bucket_rate}) + " + numerator_expr
            denominator_expr = f"sum({classic_count_rate}) + " + denominator_expr
            expression = "(" + numerator_expr + ") / (" + denominator_expr + ")"
            coverage_expr = f"histogram_count({rate}) or {classic_count_rate}"
        expected_sources = tuple(plan["sources"])
        item = query_record(server, expression, at_ms, CONTRACT, planned["case_id"],
                            "source_local_rate_fraction", expected_sources, coverage_expr)
        numerator = numeric_auxiliary(server, numerator_expr, at_ms, CONTRACT, planned["case_id"],
                                      "rate_numerator", expected_sources, item["coverage"])
        denominator = numeric_auxiliary(server, denominator_expr, at_ms, CONTRACT, planned["case_id"],
                                        "rate_denominator", expected_sources, item["coverage"])
        diagnostics = sample_diagnostics(events, plan["sample_schedule"], plan["scenario_id"],
                                         config, start, end, expected_sources)
        counts = {source: sum(diagnostics[source]["samples_per_label_epoch"].values()) for source in expected_sources}
        duplicate_members = planned["telemetry_event_coverage"]["duplicate_count"]
        reset_in_window = (plan["scenario_id"] == "ordinary_counter_reset" and
                           any(start < s["sample_second"] <= end and s["intended_state"] == "reset"
                               for s in plan["sample_schedule"]))
        status = item["engine"]["status"]
        if duplicate_members > 0:
            status = "GUARD_DUPLICATE_EVENT_COVERAGE"
        elif reset_in_window:
            status = "GUARD_COUNTER_RESET"
        elif planned["telemetry_event_coverage"]["missing_count"] > 0 or any(not d["has_rate_pair"] for d in diagnostics.values()) or item["coverage"]["reason"] != "COMPLETE":
            status = "GUARD_INCOMPLETE_RATE_COVERAGE"
        elif planned["oracle"]["status"] not in {"PASS", "BREACH"}:
            status = "ORACLE_UNDEFINED"
        if plan["scenario_id"] == "classic_native_coexist":
            merge_rate = {"status": "INCOMPATIBLE_MIXED_CLASSIC_NATIVE", "reason": "no single native histogram merge across classic and native series"}
            snapshot = {"status": "INCOMPATIBLE_MIXED_CLASSIC_NATIVE"}
        else:
            merged = f"sum({rate})"
            merge_rate = query_record(server, f"histogram_fraction(-Inf, 0.2, {merged})",
                                      at_ms, CONTRACT, planned["case_id"], "merge_first_rate_fraction",
                                      expected_sources, coverage_expr)
            instant = metric
            snapshot_coverage = f"histogram_count({instant})"
            snapshot = {"status": "DIAGNOSTIC_NOT_RATE_TRUTH",
                        "source_local": query_record(server,
                            f"sum(histogram_fraction(-Inf, 0.2, {instant}) * histogram_count({instant})) / sum(histogram_count({instant}))",
                            at_ms, CONTRACT, planned["case_id"], "source_local_cumulative_snapshot",
                            expected_sources, snapshot_coverage),
                        "merge_first": query_record(server, f"histogram_fraction(-Inf, 0.2, sum({instant}))",
                            at_ms, CONTRACT, planned["case_id"], "merge_first_cumulative_snapshot",
                            expected_sources, snapshot_coverage)}
        windows.append({**planned, "engine_status": status,
                        "engine": item["engine"], "query": item,
                        "merge_first_rate": merge_rate, "cumulative_snapshot_diagnostics": snapshot,
                        "numerator": numerator, "denominator": denominator,
                        "source_sample_counts_in_range": counts,
                        "sample_diagnostics": diagnostics,
                        "duplicate_event_memberships": duplicate_members,
                        "reset_sample_in_window": reset_in_window,
                        "point_decision": item["engine"]["point_decision"] if status == "VALUE" else "UNAVAILABLE",
                        "rate_unit": "events per second",
                        "oracle_unit": "events within [end-W,end)",
                        "note": "PromQL samples use (end-W,end]; extrapolation is retained, not truth-adjusted."})
    return {"status": "COMPLETE", "scenario_id": plan["scenario_id"], "seed": plan["seed"],
            "source_count": plan["source_count"], "input_sha256": __import__("hashlib").sha256(raw).hexdigest(),
            "accepted": acceptance, "windows": windows}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prometheus", type=Path, required=True)
    parser.add_argument("--approval", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--stores", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    freeze_sha = (ROOT / "artifacts/phase4fh/FREEZE_MANIFEST.sha256").read_text().strip()
    authorize_execution(ROOT, ROOT / "artifacts/phase4fh/FREEZE_MANIFEST.json", freeze_sha,
                        args.approval, ("temporal_migration",), args.run_id)
    config, config_sha = load_config(ROOT / "configs/phase4fh/candidate_v1.json")
    args.output.mkdir(parents=True, exist_ok=True)
    units = []
    for scenario in config["temporal"]["scenario_types"]:
        for source_count in config["temporal"]["source_counts"]:
            for seed in config["temporal"]["final_seeds"]:
                unit = f"mig:{scenario}:{source_count}:{seed}"
                unit_path = args.output / (unit.replace(":", "__") + ".json")
                if unit_path.exists():
                    validate_unit(unit_path, config_sha, unit, args.run_id)
                    units.append(unit_path.name)
                    continue
                plan = realization(config, scenario, seed, source_count)
                store = args.stores / unit.replace(":", "__")
                try:
                    with PrometheusServer(args.prometheus, store) as server:
                        payload = execute_one(server, config, plan, (int(time.time()) - 480) * 1000)
                except (OSError, TimeoutError, ConnectionError, RuntimeError) as exc:
                    payload = {"status": "FAILED", "reason": type(exc).__name__ + ": " + str(exc),
                               "planned_case_ids": [w["case_id"] for w in plan["windows"]],
                               "retry_policy": "new approved run ID and fresh output/store roots",
                               "windows": [{**w, "engine_status": "FAILED_RUN"} for w in plan["windows"]]}
                atomic_unit(args.output, unit, payload, config_sha, args.run_id)
                units.append(unit_path.name)
    all_windows = [w for name in units for w in json.loads((args.output / name).read_bytes())["payload"]["windows"]]
    if len(units) != 84 or len(all_windows) != 756:
        raise ValidationError("temporal final campaign ledger incomplete")
    failed_units = sum(json.loads((args.output / name).read_bytes())["payload"]["status"] != "COMPLETE" for name in units)
    (args.output / "TEMPORAL_SUMMARY.json").write_text(json.dumps({"units": 84, "windows": 756,
        "failed_units": failed_units,
        "decided": sum(w["engine_status"] == "VALUE" for w in all_windows),
        "guarded": sum(w["engine_status"].startswith("GUARD") for w in all_windows),
        "raw_vs_rate_false_breach": sum(w["engine_status"] == "VALUE" and w["point_decision"] == "BREACH" and w["oracle"]["status"] == "PASS" for w in all_windows),
        "raw_vs_rate_missed_breach": sum(w["engine_status"] == "VALUE" and w["point_decision"] == "PASS" and w["oracle"]["status"] == "BREACH" for w in all_windows),
        "status": "COMPLETE" if failed_units == 0 else "PARTIAL"}, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"realizations": len(units), "windows": len(all_windows)}, sort_keys=True))
    if failed_units:
        raise SystemExit("temporal campaign has failed units; preserve explicit ledger")


if __name__ == "__main__":
    main()
