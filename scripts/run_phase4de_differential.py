"""Thirty independent, bounded synthetic cohorts against the pinned live engine."""

import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import random
import time

from histmergebench.benchmark import METHODS, _encode_method, run_batch
from histmergebench.engine import PrometheusServer
from histmergebench.model import SLOContract
from histmergebench.remote_write import Series, labels, request_v2, snappy_block
from scripts.run_phase4de_engine import classic_series, fixture_rows, histogram_series, method_queries, query_record, numeric_auxiliary

ROOT = Path(__file__).resolve().parents[1]
LATENCIES = ("0", "0.05", "0.099999999999", "0.1", "0.149999999999", "0.15",
             "0.175", "0.199999999999", "0.2", "0.200000000001", "0.3", "0.5", "1")
THRESHOLDS = ("0.1", "0.15", "0.175", "0.2", "0.3")


def cohort(index):
    rng = random.Random(20261220 + index)
    sources = tuple(f"s{i:02d}" for i in range(2 if index % 2 == 0 else 8))
    groups = []
    for source in sources:
        for _ in range(5 if index % 3 == 0 else 4):
            latency = rng.choice(LATENCIES) if index % 3 else LATENCIES[rng.randrange(0, len(LATENCIES), 2)]
            groups.append((source, latency, rng.randrange(1, 5)))
    scope, rows = fixture_rows(f"differential_{index:02d}", groups, sources)
    contract = SLOContract(f"differential_{index:02d}", THRESHOLDS[index % len(THRESHOLDS)], "s",
                           "0.95" if index % 2 == 0 else "0.99")
    return scope, rows, contract, sources


def encoded_series(index, scope, rows, sources, at_ms):
    out = []
    prefix = f"hmb_d{index:02d}_"
    for method_id, family, _, layouts in METHODS:
        snapshots = _encode_method(scope, rows, sources, family, layouts, method_id)
        metric = prefix + method_id
        if method_id == "aligned_classic_cumulative":
            for source, snapshot in zip(sources, snapshots):
                out.extend(classic_series(metric, source, snapshot, at_ms))
        else:
            for source, snapshot in zip(sources, snapshots):
                out.append(histogram_series(metric, source, snapshot, at_ms))
    for source in sources:
        selected = tuple(row for row in rows if row.source_id == source)
        good = sum(row.latency_seconds <= Fraction(1, 5) for row in selected)
        for metric, count in ((prefix + "counter_good", good), (prefix + "counter_total", len(selected))):
            out.append(Series(labels(__name__=metric, src=source),
                              samples=((at_ms, float(count)),), metric_type=1))
    return tuple(out)


def remap_plan(plan, index, method_id):
    if plan is None:
        return None
    old = "hmb_" + method_id if method_id != "counter_200ms" else "hmb_counter_"
    new = f"hmb_d{index:02d}_" + (method_id if method_id != "counter_200ms" else "counter_")
    return {key: value.replace(old, new) for key, value in plan.items()}


def execute(prometheus: Path, output: Path):
    output.mkdir(parents=True, exist_ok=True)
    at_ms = (int(time.time()) - 180) * 1000
    ledger = []
    accepted = []
    (output / "inputs").mkdir(exist_ok=True)
    with PrometheusServer(prometheus, output / "differential_server") as server:
        for index in range(30):
            scope, rows, contract, sources = cohort(index)
            series = encoded_series(index, scope, rows, sources, at_ms)
            raw = request_v2(series)
            compressed = snappy_block(raw)
            (output / "inputs" / f"cohort_{index:02d}.protobuf").write_bytes(raw)
            (output / "inputs" / f"cohort_{index:02d}.snappy").write_bytes(compressed)
            response = server.write_v2(compressed,
                                       sum(len(s.histograms) for s in series),
                                       sum(len(s.samples) for s in series))
            accepted.append({"cohort": index, "protobuf_sha256": hashlib.sha256(raw).hexdigest(),
                             "snappy_sha256": hashlib.sha256(compressed).hexdigest(),
                             "protobuf_bytes": len(raw), "snappy_bytes": len(compressed), **response})
            model_case, = run_batch(((scope, rows),), (contract,))
            boundary_diagnostic = any(row.latency_text in {"0.099999999999", "0.149999999999",
                                                               "0.199999999999", "0.200000000001"}
                                      for row in rows)
            for model in model_case["methods"]:
                method_id = model.method_id
                plan = remap_plan(method_queries(method_id, contract.threshold_seconds), index, method_id)
                base = {"cohort": index, "case_id": scope.scenario_id, "method_id": method_id,
                        "contract_id": contract.contract_id, "threshold_seconds": str(contract.threshold_seconds),
                        "target": str(contract.target), "source_ids": list(sources),
                        "boundary_diagnostic": boundary_diagnostic,
                        "oracle": model_case["oracle"].to_dict(), "model": model.to_dict()}
                if plan is None:
                    ledger.append({**base, "status": "UNSUPPORTED_FIXED_COUNTER", "queries": None})
                    continue
                item = query_record(server, plan["estimate"], at_ms, contract, scope.scenario_id,
                                    method_id, sources, plan["coverage"])
                item["numerator"] = numeric_auxiliary(server, plan["numerator"], at_ms, contract,
                                                       scope.scenario_id, method_id, sources, item["coverage"])
                item["denominator"] = numeric_auxiliary(server, plan["denominator"], at_ms, contract,
                                                         scope.scenario_id, method_id, sources, item["coverage"])
                engine = item["engine"]
                signed = engine["value"] - model.point if engine["status"] == "VALUE" and model.point is not None else None
                exact_numerator_match = None
                if method_id in {"aligned_classic_cumulative", "counter_200ms"}:
                    exact_numerator_match = item["numerator"]["status"] == "VALUE" and item["numerator"]["value"] == float(model_case["oracle"].k)
                ledger.append({**base, **item, "status": engine["status"],
                               "signed_difference": signed,
                               "absolute_difference": None if signed is None else abs(signed),
                               "decision_match_model": None if signed is None else engine["point_decision"] == model.point_decision,
                               "exact_numerator_match": exact_numerator_match,
                               "unexpected_mixed_merge_value": method_id == "mixed_custom_exp_merge" and engine["status"] != "NO_SERIES",
                               "count_matches": item["denominator"]["status"] == "VALUE" and
                                                item["denominator"]["value"] == float(model_case["oracle"].n)})
            (output / "DIFFERENTIAL_RESULTS.partial.json").write_text(json.dumps({"records": ledger, "accepted": accepted}, indent=2, sort_keys=True))
    finite = [r for r in ledger if r.get("absolute_difference") is not None]
    mismatches = [r for r in ledger if
                  (r.get("model", {}).get("point") is not None and
                   (r.get("absolute_difference") is None or r["absolute_difference"] > 1e-10 or
                    not r.get("decision_match_model") or not r.get("count_matches") or
                    r.get("exact_numerator_match") is False))
                  or r.get("unexpected_mixed_merge_value")]
    result = {"version": "phase4de.completion.v1", "cohorts": 30, "records": ledger,
              "accepted": accepted, "numeric_pairs": len(finite),
              "max_absolute_difference": max((r["absolute_difference"] for r in finite), default=None),
              "mismatch_count": len(mismatches), "mismatches": mismatches,
              "tolerance": 1e-10, "seed_base": 20261220,
              "boundary_note": "Raw oracle uses exact decimal fractions; binary64 engine values at neighboring boundaries are diagnostic."}
    (output / "DIFFERENTIAL_RESULTS.json").write_text(json.dumps(result, indent=2, sort_keys=True))
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--prometheus", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = execute(args.prometheus, args.output)
    print(json.dumps({"cohorts": result["cohorts"], "numeric_pairs": result["numeric_pairs"],
                      "mismatch_count": result["mismatch_count"]}, sort_keys=True))
    if result["mismatch_count"]:
        raise SystemExit("supported differential mismatch; inspect ledger")


if __name__ == "__main__":
    main()
