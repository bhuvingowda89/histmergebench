"""Pinned promtool fixtures plus bounded live synthetic RW2/API conformance.

Requires a checksum-verified Prometheus/promtool pair from prepare_phase4de_binary.py
and loopback socket permission. Writes real observations only; never substitutes model values.
"""

import argparse
import atexit
import hashlib
import json
from decimal import Decimal
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from zipfile import ZipFile

from histmergebench import Observation, Scope, SourceState, evaluate
from histmergebench.benchmark import METHODS, _encode_method, run_batch
from histmergebench.engine import PrometheusServer, coverage_from_response, parse_query_response, query
from histmergebench.histogram import ALIGNED, encode_custom
from histmergebench.model import SLOContract, exploratory_grid
from histmergebench.remote_write import Series, SyntheticFixtureHistogram, labels, request_v2, snappy_block
from histmergebench.migration import coverage_check, planned_migration_matrix

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "HistMergeBench_Phase3E_Validation.zip"


def fixtures(promtool: Path, output: Path):
    names = ("promtool_conformance_v3_17_0.yml", "migration_conformance.yml")
    results = []
    with ZipFile(ARCHIVE) as source:
        for name in names:
            data = source.read("HistMergeBench_Phase3E/" + name)
            target = output / name
            target.write_bytes(data)
            run = subprocess.run([str(promtool), "test", "rules", str(target)],
                                 capture_output=True, text=True, timeout=60)
            result = {"name": name, "source_sha256": hashlib.sha256(data).hexdigest(),
                      "command": [str(promtool), "test", "rules", str(target)],
                      "exit_code": run.returncode, "stdout": run.stdout, "stderr": run.stderr}
            results.append(result)
            (output / (name + ".log")).write_text(run.stdout + run.stderr + f"\nEXIT_CODE={run.returncode}\n")
    return results


def fixture_rows(name, groups, source_ids):
    scope = Scope("synthetic-engine", name, "cohort-1", "file_order",
                  tuple(SourceState(s, "complete") for s in source_ids), config_id="engine-v1")
    rows = []
    for group_index, (source, latency, count) in enumerate(groups):
        for local in range(count):
            i = len(rows)
            rows.append(Observation(scope.dataset_id, "synthetic", scope.scenario_id, scope.scope_id,
                                    str(i), source, latency, "s", f"synthetic:{name}:{group_index}:{local}"))
    return scope, tuple(rows)


def histogram_series(metric, source, snapshot, at_ms):
    return Series(labels(__name__=metric, src=source), histograms=((at_ms, snapshot),), metric_type=3)


def classic_series(metric, source, snapshot, at_ms):
    cumulative = snapshot.cumulative()
    out = []
    for edge, count in zip(snapshot.layout, cumulative[:-1]):
        out.append(Series(labels(__name__=metric + "_bucket", src=source, le=str(float(edge))),
                          samples=((at_ms, float(count)),), metric_type=1))
    out.append(Series(labels(__name__=metric + "_bucket", src=source, le="+Inf"),
                      samples=((at_ms, float(snapshot.n)),), metric_type=1))
    out.append(Series(labels(__name__=metric + "_count", src=source),
                      samples=((at_ms, float(snapshot.n)),), metric_type=1))
    out.append(Series(labels(__name__=metric + "_sum", src=source),
                      samples=((at_ms, float(snapshot.sum_seconds)),), metric_type=1))
    return out


def method_queries(method_id, threshold_seconds):
    """Fixed query plan shared by live execution and deterministic preflight artifact."""
    threshold = str(float(threshold_seconds))
    if method_id == "counter_200ms":
        if threshold != "0.2":
            return None
        return {"estimate": "sum(hmb_counter_good) / sum(hmb_counter_total)",
                "numerator": "sum(hmb_counter_good)", "denominator": "sum(hmb_counter_total)",
                "coverage": "hmb_counter_total"}
    metric = "hmb_" + method_id
    if method_id == "aligned_classic_cumulative":
        return {"estimate": f'sum({metric}_bucket{{le="{threshold}"}}) / sum({metric}_count)',
                "numerator": f'sum({metric}_bucket{{le="{threshold}"}})',
                "denominator": f"sum({metric}_count)", "coverage": metric + "_count"}
    estimate = (f"histogram_fraction(-Inf, {threshold}, sum({metric}))" if method_id.endswith("merge") else
                f"sum(histogram_fraction(-Inf, {threshold}, {metric}) * histogram_count({metric})) / sum(histogram_count({metric}))")
    numerator = (f"histogram_fraction(-Inf, {threshold}, sum({metric})) * histogram_count(sum({metric}))"
                 if method_id.endswith("merge") else
                 f"sum(histogram_fraction(-Inf, {threshold}, {metric}) * histogram_count({metric}))")
    return {"estimate": estimate, "numerator": numerator,
            "denominator": f"sum(histogram_count({metric}))",
            "coverage": f"histogram_count({metric})"}


def migration_discrepancies(records, expected):
    """Unsupported methods have no engine response and remain in the ledger."""
    mismatches = []
    for record in records:
        actual = record.get("engine")
        if actual is None:
            continue
        case = actual["case_id"]
        if case not in expected:
            continue
        status, expected_value = expected[case]
        value = actual.get("value")
        if actual["status"] != status or (expected_value is not None and
                                          (value is None or abs(value - expected_value) > 1e-10)):
            mismatches.append({"case": case, "expected_status": status,
                               "expected_value": expected_value, "actual": actual})
    return mismatches


def make_live_inputs(at_ms):
    series = []
    golden = json.loads((ROOT / "fixtures/phase4bc/golden_cases.json").read_text())
    scopes = {}
    for name in ("golden_a", "golden_b"):
        spec = golden[name]
        sources = tuple(sorted({g[0] for g in spec["groups"]}))
        scope, rows = fixture_rows(name, spec["groups"], sources)
        scopes[name] = (scope, rows)
        for source in sources:
            layout = tuple(__import__("fractions").Fraction(x) for x in spec[f"layout_{source.lower()}_seconds"])
            snap = encode_custom(scope, source, (r for r in rows if r.source_id == source), layout, f"engine:{name}:{source}")
            series.append(histogram_series("hmb_" + name, source, snap, at_ms))
    matrix_fixture = json.loads((ROOT / "fixtures/phase4a/golden.json").read_text())
    groups = [(g["source_id"], str(Decimal(g["latency_text"]) / Decimal(1000)), g["count"])
              for g in matrix_fixture["groups"]]
    scope, rows = fixture_rows("fixed_matrix", groups, ("A", "B"))
    scopes["fixed_matrix"] = (scope, rows)
    source_ids = ("A", "B")
    for method_id, family, mode, layouts in METHODS:
        metric = "hmb_" + method_id
        snapshots = _encode_method(scope, rows, source_ids, family, layouts, method_id)
        if method_id == "aligned_classic_cumulative":
            for source, snap in zip(source_ids, snapshots):
                series.extend(classic_series(metric, source, snap, at_ms))
        else:
            for source, snap in zip(source_ids, snapshots):
                series.append(histogram_series(metric, source, snap, at_ms))
    for source in source_ids:
        selected = [r for r in rows if r.source_id == source]
        for metric, count in (("hmb_counter_good", sum(r.latency_seconds <= __import__("fractions").Fraction(1, 5) for r in selected)),
                              ("hmb_counter_total", len(selected))):
            series.append(Series(labels(__name__=metric, src=source), samples=((at_ms, float(count)),), metric_type=1))
    # Phase 3E corrected synthetic migration fixture, encoded as RW2 native histograms.
    custom = SyntheticFixtureHistogram(-53, 100, 48.0, 0, (0, 80, 20, 0), (0.0, .5, 1.0))
    exp = SyntheticFixtureHistogram(0, 100, 44.0, -1, (90, 10))
    switch_back = SyntheticFixtureHistogram(-53, 110, 52.8, 0, (0, 88, 22, 0), (0.0, .5, 1.0))
    t0 = at_ms - 120000
    t1 = at_ms - 60000
    series.extend((
        Series(labels(__name__="hmb_mixed_latency", src="custom"), histograms=((t0, custom),), metric_type=3),
        Series(labels(__name__="hmb_mixed_latency", src="exp"), histograms=((t0, exp),), metric_type=3),
        Series(labels(__name__="hmb_switch_latency", src="switch"), histograms=((t0, custom), (t1, exp), (at_ms, switch_back)), metric_type=3),
        Series(labels(__name__="hmb_missing_latency", src="custom"), histograms=((t0, custom),), metric_type=3),
    ))
    return tuple(series), scopes, (t0, t1, at_ms)


def query_record(server, expression, at_ms, contract, case_id, method_id, expected_sources, coverage_expression, is_fraction=True):
    coverage_http, _, coverage_body = query(server.base, coverage_expression, at_ms / 1000)
    if coverage_http != 200:
        raise RuntimeError("coverage query failed")
    coverage = coverage_from_response(coverage_body, expected_sources)
    http_status, _, raw = query(server.base, expression, at_ms / 1000)
    result = parse_query_response(raw, http_status, engine_version="3.17.0", case_id=case_id,
                                  method_id=method_id, query_id=expression, source_ids=expected_sources,
                                  contract=contract, returned_source_ids=tuple(coverage["returned_source_ids"]),
                                  is_fraction=is_fraction)
    return {"expression": expression, "query_time_ms": at_ms,
            "coverage_expression": coverage_expression, "coverage": coverage, "engine": result.to_dict()}


def numeric_auxiliary(server, expression, at_ms, contract, case_id, method_id, source_ids, coverage):
    status, _, raw = query(server.base, expression, at_ms / 1000)
    parsed = parse_query_response(raw, status, engine_version="3.17.0", case_id=case_id,
                                  method_id=method_id, query_id=expression, source_ids=source_ids,
                                  contract=contract, returned_source_ids=tuple(coverage["returned_source_ids"]),
                                  is_fraction=False)
    return parsed.to_dict()


def live(prometheus: Path, output: Path):
    at_ms = (int(time.time()) - 180) * 1000
    series, scopes, (t0, t1, t2) = make_live_inputs(at_ms)
    raw = request_v2(series)
    compressed = snappy_block(raw)
    (output / "SYNTHETIC_REQUEST.protobuf").write_bytes(raw)
    (output / "SYNTHETIC_REQUEST.snappy").write_bytes(compressed)
    planned_hist = sum(len(s.histograms) for s in series)
    planned_samples = sum(len(s.samples) for s in series)
    records = []
    scratch = Path(tempfile.mkdtemp(prefix="hmb-live-", dir="/private/tmp"))
    atexit.register(shutil.rmtree, scratch, ignore_errors=True)
    with PrometheusServer(prometheus, scratch / "store") as server:
        acceptance = server.write_v2(compressed, planned_hist, planned_samples)
        for name in ("golden_a", "golden_b"):
            scope, rows = scopes[name]
            source_ids = tuple(s.source_id for s in scope.source_states)
            threshold = "0.3"
            metric = "hmb_" + name
            count = query_record(server, f"histogram_count(sum({metric}))", at_ms,
                                 SLOContract("count", threshold, "s", "0.95"), name, "count",
                                 source_ids, f"histogram_count({metric})", is_fraction=False)
            records.append(count)
            for q in ("0.95", "0.99") if name == "golden_a" else ("0.95",):
                contract = SLOContract(f"q{q}", threshold, "s", q)
                truth = evaluate(scope, rows, contract)
                for method, expr in (("merge", f"histogram_fraction(-Inf, 0.3, sum({metric}))"),
                                     ("local", f"sum(histogram_fraction(-Inf, 0.3, {metric}) * histogram_count({metric})) / sum(histogram_count({metric}))")):
                    item = query_record(server, expr, at_ms, contract, name, method, source_ids,
                                        f"histogram_count({metric})")
                    item["oracle"] = truth.to_dict()
                    records.append(item)
        scope, rows = scopes["fixed_matrix"]
        model_cases = run_batch(((scope, rows),), exploratory_grid())
        for case in model_cases:
            contract = next(c for c in exploratory_grid() if c.contract_id == case["contract_id"])
            for model in case["methods"]:
                mid = model.method_id
                plan = method_queries(mid, contract.threshold_seconds)
                if plan is None:
                    records.append({"case_id": "fixed_matrix", "method_id": mid,
                                    "contract_id": contract.contract_id, "status": "UNSUPPORTED_FIXED_COUNTER"})
                    continue
                expr, numerator_expr, denominator_expr, coverage_expr = (
                    plan["estimate"], plan["numerator"], plan["denominator"], plan["coverage"])
                item = query_record(server, expr, at_ms, contract, "fixed_matrix", mid, ("A", "B"), coverage_expr)
                item["case_id"] = "fixed_matrix"
                item["method_id"] = mid
                item["contract_id"] = contract.contract_id
                item["oracle"] = case["oracle"].to_dict()
                item["model"] = model.to_dict()
                item["numerator"] = numeric_auxiliary(server, numerator_expr, at_ms, contract, "fixed_matrix", mid,
                                                       ("A", "B"), item["coverage"])
                item["denominator"] = numeric_auxiliary(server, denominator_expr, at_ms, contract, "fixed_matrix", mid,
                                                         ("A", "B"), item["coverage"])
                engine = item["engine"]
                if engine["status"] == "VALUE" and model.point is not None:
                    item["signed_difference"] = engine["value"] - model.point
                    item["absolute_difference"] = abs(item["signed_difference"])
                    item["decision_match_model"] = engine["point_decision"] == model.point_decision
                elif model.point is not None:
                    item["mismatch_class"] = "EXPECTED_NUMERIC_BUT_ENGINE_UNAVAILABLE"
                elif mid == "mixed_custom_exp_merge" and engine["status"] != "NO_SERIES":
                    item["mismatch_class"] = "EXPECTED_MIXED_MERGE_NO_SERIES"
                records.append(item)
        migration_contract = SLOContract("migration", "0.5", "s", "0.95")
        for case_id, expr, when, expected in (
            ("mixed_merge", "histogram_fraction(-Inf, 0.5, sum(hmb_mixed_latency))", t0, ("custom", "exp")),
            ("mixed_count", "sum(histogram_count(hmb_mixed_latency))", t0, ("custom", "exp")),
            ("mixed_local", "sum(histogram_fraction(-Inf, 0.5, hmb_mixed_latency) * histogram_count(hmb_mixed_latency)) / sum(histogram_count(hmb_mixed_latency))", t0, ("custom", "exp")),
            ("switch_two_rate", "histogram_count(rate(hmb_switch_latency[2m]))", t1, ("switch",)),
            ("switch_two_fraction", "histogram_fraction(-Inf, 0.5, rate(hmb_switch_latency[2m]))", t1, ("switch",)),
            ("switch_three_rate", "histogram_count(rate(hmb_switch_latency[3m]))", t2, ("switch",)),
            ("missing_source_guard", "sum(histogram_count(hmb_missing_latency))", t0, ("custom", "exp")),
        ):
            coverage_expr = ("histogram_count(hmb_switch_latency)" if "switch" in case_id else
                             "histogram_count(hmb_missing_latency)" if "missing" in case_id else
                             "histogram_count(hmb_mixed_latency)")
            item = query_record(server, expr, when, migration_contract, case_id, case_id, expected, coverage_expr,
                                is_fraction=case_id in {"mixed_merge", "mixed_local", "switch_two_fraction"})
            records.append(item)
        duplicate = coverage_check(("event-1", "event-2"), ("event-1", "event-1", "event-2"))
        result = {"version": "phase4de.v1", "protocol": "RW2 Snappy block", "request_uncompressed_bytes": len(raw),
                  "request_snappy_bytes": len(compressed), "planned_histograms": planned_hist,
                  "planned_samples": planned_samples, "acceptance": acceptance,
                  "records": records, "migration_plan": planned_migration_matrix(),
                  "duplicate_coverage_guard": duplicate,
                  "server_args": server.args}
        pairs = [r for r in records if "absolute_difference" in r]
        missing_or_status = [r for r in records if r.get("mismatch_class")]
        denominator_mismatches = []
        exact_numerator_mismatches = []
        for record in records:
            if record.get("case_id") != "fixed_matrix" or "denominator" not in record:
                continue
            denominator = record["denominator"]
            if denominator["status"] != "VALUE" or denominator["value"] != 200.0:
                denominator_mismatches.append({"method_id": record["method_id"],
                                               "contract_id": record["contract_id"], "actual": denominator})
            if record["method_id"] in {"aligned_classic_cumulative", "counter_200ms"}:
                numerator = record["numerator"]
                expected_k = record["oracle"]["k"]
                if numerator["status"] != "VALUE" or numerator["value"] != float(expected_k):
                    exact_numerator_mismatches.append({"method_id": record["method_id"],
                                                       "contract_id": record["contract_id"],
                                                       "expected_k": expected_k, "actual": numerator})
        golden_expected = {("golden_a", "merge", "0.95"): .8875,
                           ("golden_a", "local", "0.95"): .975,
                           ("golden_a", "merge", "0.99"): .8875,
                           ("golden_a", "local", "0.99"): .975,
                           ("golden_b", "merge", "0.95"): .97,
                           ("golden_b", "local", "0.95"): .97}
        golden_mismatches = []
        for record in records:
            if record.get("oracle") is None or record.get("model") is not None:
                continue
            key = (record["engine"]["case_id"], record["engine"]["method_id"],
                   str(record["engine"]["target"]["numerator"] / record["engine"]["target"]["denominator"]))
            expected_value = golden_expected.get(key)
            if expected_value is not None and (record["engine"]["status"] != "VALUE" or
                                               abs(record["engine"]["value"] - expected_value) > 1e-10):
                golden_mismatches.append({"key": key, "expected": expected_value, "actual": record["engine"]})
        migration_expected = {
            "mixed_merge": ("NO_SERIES", None), "mixed_count": ("VALUE", 200.0),
            "mixed_local": ("VALUE", .85), "switch_two_rate": ("VALUE", 100 / 60),
            "switch_two_fraction": ("VALUE", .9), "switch_three_rate": ("NO_SERIES", None),
            "missing_source_guard": ("INCOMPLETE_COVERAGE", None),
        }
        migration_mismatches = migration_discrepancies(records, migration_expected)
        result["comparison_summary"] = {
            "numeric_pairs": len(pairs),
            "max_absolute_difference": max((r["absolute_difference"] for r in pairs), default=None),
            "tolerance": 1e-10,
            "over_tolerance": [dict(case_id=r.get("case_id", "fixed_matrix"), method_id=r.get("method_id"),
                                    contract_id=r.get("contract_id"), difference=r["signed_difference"])
                               for r in pairs if r["absolute_difference"] > 1e-10],
            "decision_mismatches": sum(not r.get("decision_match_model", True) for r in pairs),
            "unexpected_statuses": missing_or_status,
            "denominator_mismatches": denominator_mismatches,
            "exact_numerator_mismatches": exact_numerator_mismatches,
            "golden_mismatches": golden_mismatches,
            "migration_mismatches": migration_mismatches,
        }
    shutil.copyfile(scratch / "store" / "server.log", output / "live_server.log")
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prometheus", type=Path, required=True)
    parser.add_argument("--promtool", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/phase4de/live")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    tool = fixtures(args.promtool, args.output)
    (args.output / "PROMTOOL_RESULTS.json").write_text(json.dumps(tool, indent=2, sort_keys=True))
    if any(item["exit_code"] != 0 for item in tool):
        raise SystemExit("pinned promtool fixture failed")
    result = live(args.prometheus, args.output)
    (args.output / "ENGINE_CONFORMANCE.json").write_text(json.dumps(result, indent=2, sort_keys=True))
    if any(result["comparison_summary"][key] for key in ("over_tolerance", "decision_mismatches",
                                                        "unexpected_statuses", "denominator_mismatches",
                                                        "exact_numerator_mismatches", "golden_mismatches",
                                                        "migration_mismatches")):
        raise SystemExit("live supported-value conformance failed; see ENGINE_CONFORMANCE.json")
    print(json.dumps({"promtool": [x["exit_code"] for x in tool], "live_records": len(result["records"]),
                      "accepted_histograms": result["acceptance"]["accepted_histograms"]}, sort_keys=True))


if __name__ == "__main__":
    main()
