"""Execute the predeclared 42-window synthetic migration plan on live Prometheus."""

import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import time

from histmergebench.engine import PrometheusServer, coverage_from_response, query
from histmergebench.histogram import CUSTOM_A, CUSTOM_B, encode_custom, encode_exponential
from histmergebench.model import Observation, Scope, SLOContract, SourceState
from histmergebench.remote_write import Series, labels, request_v2, snappy_block
from scripts.generate_phase4de_migration_plan import build
from scripts.run_phase4de_engine import query_record, numeric_auxiliary

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = SLOContract("migration-q95", "0.2", "s", "0.95")
PHASES = ("pre", "during", "post")


def _latency(phase, local):
    return "0.31" if phase == "during" and local == 0 else "0.15"


def _history_events(scenario, source, end_phase):
    phases = PHASES[:PHASES.index(end_phase) + 1] if end_phase else ()
    events = [(f"{scenario}:{phase}:{source}:{i}", _latency(phase, i)) for phase in phases for i in range(5)
              if not (scenario == "complete_empty" and phase == "post")]
    if scenario == "ordinary_counter_reset":
        if end_phase in {None, "pre"}:
            events += [(f"{scenario}:prehistory:{source}:{i}", "0.15") for i in range(10)]
        elif end_phase in {"during", "post"}:
            events = [(f"{scenario}:{phase}:{source}:{i}", _latency(phase, i))
                      for phase in PHASES[1:PHASES.index(end_phase) + 1] for i in range(5)]
    return events


def _scope_rows(scenario, source, phase, events):
    scope = Scope("synthetic-migration", scenario, f"{scenario}:{phase}", "file_order",
                  (SourceState(source, "complete"),), config_id="phase4de-migration-v1")
    rows = tuple(Observation(scope.dataset_id, "synthetic", scope.scenario_id, scope.scope_id,
                             event_id, source, latency, "s", f"synthetic-event:{event_id}")
                 for event_id, latency in events)
    return scope, rows


def _family(scenario, phase, source):
    if scenario == "exp_downscale_rollout":
        return "exp3" if phase in {None, "pre"} else "exp1"
    if scenario == "exp_upscale_after":
        return "exp1" if phase in {None, "pre", "during"} else "exp3"
    if scenario == "stable_after":
        return "exp3"
    if scenario == "simultaneous_mixed":
        return "exp1" if source == "B" and phase in {"during", "post"} else "custom"
    if scenario == "same_label_switch":
        return "exp1" if phase == "during" else "custom"
    if scenario == "classic_native_coexist" and source == "A":
        return "classic"
    if scenario == "custom_removed_boundary" and phase in {"during", "post"}:
        return "custom_reduced"
    return "custom"


def _snapshot(scenario, source, phase):
    scope, rows = _scope_rows(scenario, source, phase, _history_events(scenario, source, phase))
    family = _family(scenario, phase, source)
    if family.startswith("exp"):
        return encode_exponential(scope, source, rows, int(family[-1]), f"migration:{scenario}:{phase}:{source}")
    layout = CUSTOM_B if family == "custom_reduced" else CUSTOM_A
    return encode_custom(scope, source, rows, layout, f"migration:{scenario}:{phase}:{source}")


def materialize(scenario, base_ms):
    """Four cumulative sample times: prehistory, then three 60-second phase ends."""
    metric = "hmb_mig_" + scenario
    times = {"zero": base_ms, "pre": base_ms + 60000,
             "during": base_ms + 120000, "post": base_ms + 180000}
    series = []
    schedule = {}
    for source in ("A", "B"):
        samples = []
        for phase in ("zero",) + PHASES:
            if scenario in {"missing_source", "new_label_missing"} and source == "B" and phase == "during":
                continue
            if scenario == "insufficient_samples" and source == "B" and phase in {"zero", "pre"}:
                continue
            snapshot = _snapshot(scenario, source, None if phase == "zero" else phase)
            samples.append((times[phase], snapshot))
        if scenario == "classic_native_coexist" and source == "A":
            snapshots = [(timestamp, snapshot) for timestamp, snapshot in samples]
            for edge_index, edge in enumerate(CUSTOM_A):
                series.append(Series(labels(__name__=metric + "_bucket", src=source, le=str(float(edge))),
                                     samples=tuple((t, float(s.cumulative()[edge_index])) for t, s in snapshots), metric_type=1))
            series.append(Series(labels(__name__=metric + "_bucket", src=source, le="+Inf"),
                                 samples=tuple((t, float(s.n)) for t, s in snapshots), metric_type=1))
            series.append(Series(labels(__name__=metric + "_count", src=source),
                                 samples=tuple((t, float(s.n)) for t, s in snapshots), metric_type=1))
        else:
            series.append(Series(labels(__name__=metric, src=source), histograms=tuple(samples), metric_type=3))
        schedule[source] = [t for t, _ in samples]
    if scenario == "new_label_duplicate":
        scope, rows = _scope_rows(scenario, "A", "duplicate",
                                 ((f"{scenario}:during:A:0", "0.31"),))
        duplicate_snapshot = encode_custom(scope, "A", rows, CUSTOM_A, f"migration:{scenario}:duplicate:A")
        duplicated = ((times["during"], duplicate_snapshot), (times["post"], duplicate_snapshot))
        series.append(Series(labels(__name__=metric, src="A", epoch="new"),
                             histograms=duplicated, metric_type=3))
        schedule["A:new"] = [t for t, _ in duplicated]
    return tuple(series), schedule, times


def execute(prometheus: Path, output: Path):
    output.mkdir(parents=True, exist_ok=True)
    plan = build()
    base_ms = (int(time.time()) - 300) * 1000
    observed = []
    ingestions = []
    (output / "inputs").mkdir(exist_ok=True)
    with PrometheusServer(prometheus, output / "migration_server") as server:
        for scenario_spec in plan["plan"]:
            scenario = scenario_spec["scenario_id"]
            series, schedule, times = materialize(scenario, base_ms)
            raw = request_v2(series)
            compressed = snappy_block(raw)
            (output / "inputs" / f"{scenario}.protobuf").write_bytes(raw)
            (output / "inputs" / f"{scenario}.snappy").write_bytes(compressed)
            acceptance = server.write_v2(compressed,
                                         sum(len(s.histograms) for s in series),
                                         sum(len(s.samples) for s in series))
            ingestions.append({"scenario_id": scenario, "schedule_ms": schedule, "acceptance": acceptance,
                               "protobuf_sha256": hashlib.sha256(raw).hexdigest(),
                               "snappy_sha256": hashlib.sha256(compressed).hexdigest(),
                               "protobuf_bytes": len(raw), "snappy_bytes": len(compressed)})
            metric = "hmb_mig_" + scenario
            for planned in (w for w in plan["windows"] if w["scenario_id"] == scenario):
                phase = planned["phase"]
                end_ms = times[phase]
                range_samples = {label: sum(end_ms - 120000 < sample_ms <= end_ms for sample_ms in sample_times)
                                 for label, sample_times in schedule.items()}
                rate_viable_by_count = sorted(label for label, count in range_samples.items() if count >= 2)
                rate = f"rate({metric}[2m])"
                coverage_expr = f"histogram_count({rate})"
                expression = (f"sum(histogram_fraction(-Inf, 0.2, {rate}) * histogram_count({rate})) "
                              f"/ sum(histogram_count({rate}))")
                numerator_expr = f"sum(histogram_fraction(-Inf, 0.2, {rate}) * histogram_count({rate}))"
                denominator_expr = f"sum(histogram_count({rate}))"
                if scenario == "classic_native_coexist":
                    expression = (f"(sum({metric}_bucket{{le=\"0.2\"}}) + "
                                  f"sum(histogram_fraction(-Inf, 0.2, {metric}) * histogram_count({metric}))) "
                                  f"/ (sum({metric}_count) + sum(histogram_count({metric})))")
                    coverage_expr = f"histogram_count({metric}) or {metric}_count"
                    numerator_expr = (f"sum({metric}_bucket{{le=\"0.2\"}}) + "
                                      f"sum(histogram_fraction(-Inf, 0.2, {metric}) * histogram_count({metric}))")
                    denominator_expr = f"sum({metric}_count) + sum(histogram_count({metric}))"
                item = query_record(server, expression, end_ms, CONTRACT, scenario, "migration_primary",
                                    ("A", "B"), coverage_expr)
                numerator = numeric_auxiliary(server, numerator_expr, end_ms, CONTRACT, scenario,
                                              "migration_numerator", ("A", "B"), item["coverage"])
                denominator = numeric_auxiliary(server, denominator_expr, end_ms, CONTRACT, scenario,
                                                "migration_denominator", ("A", "B"), item["coverage"])
                coverage = planned["telemetry_coverage"]
                rate_coverage = item["coverage"]
                status = item["engine"]["status"]
                if coverage["reason"] != "COMPLETE":
                    status = "GUARD_WITHHELD_" + coverage["reason"]
                elif planned["oracle"]["status"] == "UNDEFINED_EMPTY":
                    status = "ORACLE_UNDEFINED_EMPTY"
                elif rate_coverage["reason"] != "COMPLETE":
                    status = "GUARD_WITHHELD_RATE_SOURCE_" + rate_coverage["reason"]
                diagnostics = []
                for suffix, range_seconds in (("short", 120), ("long", 180)):
                    diag_expr = f"sum(histogram_count(rate({metric}[{range_seconds}s])))"
                    code, _, body = query(server.base, diag_expr, end_ms / 1000)
                    diagnostics.append({"query_id": suffix, "expression": diag_expr,
                                        "http_status": code, "raw_response": body.decode(errors="replace")})
                if scenario in {"simultaneous_mixed", "same_label_switch", "custom_removed_boundary"}:
                    diag_expr = f"histogram_fraction(-Inf, 0.2, sum({metric}))"
                    code, _, body = query(server.base, diag_expr, end_ms / 1000)
                    diagnostics.append({"query_id": "instant_merge", "expression": diag_expr,
                                        "http_status": code, "raw_response": body.decode(errors="replace")})
                instant_expr = (f"histogram_count({metric}) or {metric}_count" if scenario == "classic_native_coexist"
                                else f"histogram_count({metric})")
                instant_code, _, instant_raw = query(server.base, instant_expr, end_ms / 1000)
                instant_coverage = (coverage_from_response(instant_raw, ("A", "B"))
                                    if instant_code == 200 else None)
                diagnostics.append({"query_id": "instant_coverage", "expression": instant_expr,
                                    "http_status": instant_code,
                                    "raw_response": instant_raw.decode(errors="replace")})
                observed.append({**planned, "engine_status": status, "engine": item["engine"],
                                 "query": item, "diagnostics": diagnostics,
                                 "instant_coverage": instant_coverage,
                                 "sample_schedule_ms": schedule,
                                 "range_samples_per_series": range_samples,
                                 "rate_viable_series_by_sample_count": rate_viable_by_count,
                                 "engine_denominator": denominator,
                                 "engine_numerator": numerator,
                                 "query_semantics": ("instantaneous cumulative snapshot" if scenario == "classic_native_coexist"
                                                     else "sampled cumulative rate window"),
                                 "point_decision": item["engine"]["point_decision"] if status == "VALUE" else "UNAVAILABLE",
                                 "rate_vs_raw_note": ("Instant cumulative classic/native query is not a window estimate."
                                                      if scenario == "classic_native_coexist" else
                                                      "Rate uses sampled cumulative deltas and extrapolation; exact oracle uses event-time half-open windows.")})
            (output / "MIGRATION_RESULTS.partial.json").write_text(json.dumps({"windows": observed, "ingestions": ingestions}, indent=2, sort_keys=True))
    assert len(observed) == 42
    result = {"version": "phase4de.completion.v1", "windows": observed, "ingestions": ingestions,
              "summary": {"planned_windows": 42, "executed_windows": len(observed),
                          "guard_withheld": sum(w["engine_status"].startswith("GUARD_WITHHELD") for w in observed),
                          "engine_values": sum(w["engine_status"] == "VALUE" for w in observed),
                          "engine_no_series": sum(w["engine_status"] == "NO_SERIES" for w in observed),
                          "oracle_pass": plan["summary"]["oracle_pass"],
                          "oracle_breach": plan["summary"]["oracle_breach"],
                          "oracle_undefined_empty": plan["summary"]["oracle_undefined_empty"]}}
    (output / "MIGRATION_RESULTS.json").write_text(json.dumps(result, indent=2, sort_keys=True))
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prometheus", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = execute(args.prometheus, args.output)
    print(json.dumps(result["summary"], sort_keys=True))


if __name__ == "__main__":
    main()
