"""Matched synthetic Remote Write 2.0 resource smoke against real Prometheus."""

from collections import defaultdict
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import random
import statistics
import threading
import time

import psutil

from .engine import PrometheusServer, coverage_from_response, query, http_request
from .aggregate import merge_native
from .estimators import combine_local, estimate_snapshot
from .histogram import ALIGNED, CUSTOM_A, CUSTOM_B, encode_custom, encode_exponential
from .model import Observation, Scope, SourceState, SLOContract, ValidationError
from .remote_write import Series, labels, request_v2, snappy_block

SOURCES = tuple(f"s{i:02d}" for i in range(16))
FRAMES = 24
EVENTS_PER_SOURCE_FRAME = 64
SPACING_MS = 720000  # twelve minutes; 276 min total span for genuine block generation
ARMS = ("classic_aligned", "custom_hetero", "custom_uniform", "exp1", "exp2", "exp3", "exp4", "exp_mixed_3_1", "counter_200ms")
VALUES_US = (50000, 100000, 150000, 175000, 200000, 240000, 300000, 500000)
WEIGHTS = (2, 5, 12, 8, 6, 4, 2, 1)
DIAGNOSTIC_THRESHOLDS_MS = (100, 150, 175, 200, 300)
DIAGNOSTIC_TARGETS = (Fraction(95, 100), Fraction(99, 100))


def _snapshot_for_source(scope, frame, arm, source, index):
    rows = frame[source]
    if arm == "classic_aligned":
        return encode_custom(scope, source, rows, ALIGNED, f"{arm}:{source}")
    if arm.startswith("custom"):
        layout = CUSTOM_B if arm == "custom_hetero" and index % 2 else CUSTOM_A
        return encode_custom(scope, source, rows, layout, f"{arm}:{source}")
    schema = (3 if index % 2 == 0 else 1) if arm == "exp_mixed_3_1" else int(arm[-1])
    return encode_exponential(scope, source, rows, schema, f"{arm}:{source}")


def _diagnostic_expression(arm, threshold_ms, order):
    if arm == "counter_200ms":
        return "sum(bench_good_total) / sum(bench_total_total)" if threshold_ms == 200 else None
    threshold = threshold_ms / 1000
    if arm == "classic_aligned":
        edges = [float(x) for x in ALIGNED]
        if threshold in edges:
            good = f'bench_latency_seconds_bucket{{le="{threshold}"}}'
        else:
            high = next(x for x in edges if x > threshold)
            low = max(x for x in edges if x < threshold)
            fraction = (threshold - low) / (high - low)
            good = (f'(bench_latency_seconds_bucket{{le="{low}"}} + {fraction} * '
                    f'(bench_latency_seconds_bucket{{le="{high}"}} - '
                    f'bench_latency_seconds_bucket{{le="{low}"}}))')
        return f'sum({good}) / sum(bench_latency_seconds_count)'
    t = repr(threshold)
    if order == "local":
        return (f'sum(histogram_fraction(-Inf, {t}, bench_latency_seconds) * '
                f'histogram_count(bench_latency_seconds)) / sum(histogram_count(bench_latency_seconds))')
    return f'histogram_fraction(-Inf, {t}, sum(bench_latency_seconds))'


def diagnostic_matrix(server, arm, scope, final_frame, at):
    """Untimed snapshot diagnostics on the exact primary workload and timestamp."""
    snapshots = None if arm == "counter_200ms" else tuple(
        _snapshot_for_source(scope, final_frame, arm, source, index)
        for index, source in enumerate(SOURCES))
    rows = [r for source in SOURCES for r in final_frame[source]]
    result = []
    for threshold in DIAGNOSTIC_THRESHOLDS_MS:
        contract = SLOContract(f"resource_t{threshold}ms", str(threshold), "ms", "0.95")
        true_good = sum(r.latency_seconds <= contract.threshold_seconds for r in rows)
        truth = Fraction(true_good, len(rows))
        for order in ("local", "merge"):
            expression = _diagnostic_expression(arm, threshold, order)
            if expression is None:
                engine = {"status": "UNSUPPORTED_THRESHOLD", "value": None}
                estimate = None
            else:
                try:
                    value, _, _ = _query_value(server, expression, at)
                    engine = {"status": "VALUE", "value": value}
                except ValidationError as exc:
                    engine = {"status": "UNAVAILABLE", "value": None, "reason": type(exc).__name__}
                if snapshots is None:
                    estimate = None
                elif order == "local":
                    estimate = combine_local(snapshots, contract)
                else:
                    estimate = estimate_snapshot(merge_native(snapshots), contract)
            for target in DIAGNOSTIC_TARGETS:
                result.append({"threshold_ms": threshold, "target": str(float(target)), "order": order,
                               "oracle_good": true_good, "oracle_total": len(rows),
                               "oracle_fraction": {"numerator": truth.numerator, "denominator": truth.denominator},
                               "oracle_decision": "PASS" if truth >= target else "BREACH",
                               "engine": engine, "expression": expression,
                               "point_decision": None if engine["value"] is None else
                               "PASS" if engine["value"] >= float(target) else "BREACH",
                               "model_count_lower": None if estimate is None else estimate.lower_count,
                               "model_count_upper": None if estimate is None else estimate.upper_count,
                               "model_bounds_apply_to": "cumulative snapshot, not arbitrary rate",
                               "timing": "untimed diagnostic outside primary cost loop"})
    return result


def workload(seed: int):
    rng = random.Random(seed)
    scope = Scope(f"synthetic-resource-{seed}", "matched", "all-frames", "file_order",
                  tuple(SourceState(s, "complete") for s in SOURCES), config_id="phase4de-resource-v1")
    current = {source: [] for source in SOURCES}
    frames = []
    digest = hashlib.sha256()
    for frame in range(FRAMES):
        for source in SOURCES:
            for local in range(EVENTS_PER_SOURCE_FRAME):
                micros = rng.choices(VALUES_US, weights=WEIGHTS, k=1)[0]
                event_id = f"{source}:{frame}:{local}"
                digest.update(f"{event_id}:{micros}\n".encode())
                current[source].append(Observation(scope.dataset_id, "synthetic", scope.scenario_id,
                                                   scope.scope_id, event_id, source, str(micros), "us",
                                                   f"synthetic-resource:{event_id}"))
        frames.append({source: tuple(current[source]) for source in SOURCES})
    return scope, tuple(frames), digest.hexdigest()


def _series_for_frame(scope, frame, arm, timestamp_ms, start_timestamp_ms):
    series = []
    for i, source in enumerate(SOURCES):
        rows = frame[source]
        start = start_timestamp_ms
        if arm == "counter_200ms":
            good = sum(r.latency_seconds <= Fraction(1, 5) for r in rows)
            for name, count in (("bench_good_total", good), ("bench_total_total", len(rows))):
                series.append(Series(labels(__name__=name, src=source),
                                     samples=((timestamp_ms, float(count)),), metric_type=1,
                                     start_timestamp_ms=start))
        elif arm == "classic_aligned":
            snapshot = encode_custom(scope, source, rows, ALIGNED, f"{arm}:{source}")
            cumulative = snapshot.cumulative()
            for edge, count in zip(ALIGNED, cumulative[:-1]):
                series.append(Series(labels(__name__="bench_latency_seconds_bucket", src=source,
                                            le=str(float(edge))), samples=((timestamp_ms, float(count)),),
                                     metric_type=1, start_timestamp_ms=start))
            series.append(Series(labels(__name__="bench_latency_seconds_bucket", src=source, le="+Inf"),
                                 samples=((timestamp_ms, float(snapshot.n)),), metric_type=1,
                                 start_timestamp_ms=start))
            series.append(Series(labels(__name__="bench_latency_seconds_count", src=source),
                                 samples=((timestamp_ms, float(snapshot.n)),), metric_type=1,
                                 start_timestamp_ms=start))
            series.append(Series(labels(__name__="bench_latency_seconds_sum", src=source),
                                 samples=((timestamp_ms, float(snapshot.sum_seconds)),), metric_type=1,
                                 start_timestamp_ms=start))
        else:
            if arm.startswith("custom"):
                layout = CUSTOM_B if arm == "custom_hetero" and i % 2 else CUSTOM_A
                snapshot = encode_custom(scope, source, rows, layout, f"{arm}:{source}")
            else:
                schema = (3 if i % 2 == 0 else 1) if arm == "exp_mixed_3_1" else int(arm[-1])
                snapshot = encode_exponential(scope, source, rows, schema, f"{arm}:{source}")
            series.append(Series(labels(__name__="bench_latency_seconds", src=source),
                                 histograms=((timestamp_ms, snapshot),), metric_type=3,
                                 start_timestamp_ms=start))
    return tuple(series)


def _expr(arm):
    if arm == "counter_200ms":
        return "sum(bench_good_total) / sum(bench_total_total)", "sum(bench_total_total)", "bench_total_total"
    if arm == "classic_aligned":
        return 'sum(bench_latency_seconds_bucket{le="0.2"}) / sum(bench_latency_seconds_count)', "sum(bench_latency_seconds_count)", "bench_latency_seconds_count"
    return ("histogram_fraction(-Inf, 0.2, sum(bench_latency_seconds))",
            "histogram_count(sum(bench_latency_seconds))", "histogram_count(bench_latency_seconds)")


def _vector_value(raw):
    body = json.loads(raw)
    if body.get("status") != "success" or body["data"]["resultType"] != "vector" or len(body["data"]["result"]) != 1:
        raise ValidationError("resource query returned no unique value")
    return float(body["data"]["result"][0]["value"][1])


def _query_value(server, expression, at_seconds):
    start = time.perf_counter()
    status, _, raw = query(server.base, expression, at_seconds)
    elapsed_ms = (time.perf_counter() - start) * 1000
    if status != 200:
        raise ValidationError(f"resource query HTTP {status}")
    return _vector_value(raw), elapsed_ms, raw.decode("utf-8", errors="replace")


def _file_bytes(path):
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file()) if path.exists() else 0


def _tsdb_sizes(tsdb):
    blocks = []
    for child in sorted(tsdb.iterdir()):
        meta = child / "meta.json"
        if meta.is_file():
            details = json.loads(meta.read_text())
            blocks.append({"id": child.name, "bytes": _file_bytes(child),
                           "min_time_ms": details.get("minTime"), "max_time_ms": details.get("maxTime"),
                           "num_samples": details.get("stats", {}).get("numSamples"),
                           "compaction_level": details.get("compaction", {}).get("level")})
    return {"wal_bytes": _file_bytes(tsdb / "wal"), "head_chunks_bytes": _file_bytes(tsdb / "chunks_head"),
            "blocks": blocks, "block_bytes": sum(b["bytes"] for b in blocks),
            "other_root_files_bytes": sum(p.stat().st_size for p in tsdb.iterdir() if p.is_file())}


def _wait_for_live_block(tsdb: Path, timeout_seconds=90):
    """Inspect live block metadata before snapshot can create a head-derived block."""
    deadline = time.monotonic() + timeout_seconds
    history = []
    while True:
        sizes = _tsdb_sizes(tsdb)
        history.append({"elapsed_seconds": round(timeout_seconds - max(0, deadline - time.monotonic()), 3),
                        "blocks": sizes["blocks"]})
        if any((block["num_samples"] or 0) > 0 for block in sizes["blocks"]):
            return sizes, history
        if time.monotonic() >= deadline:
            raise ValidationError("no nonempty live TSDB block within 90s; block polling=" + json.dumps(history))
        time.sleep(2)


def run_arm(executable: Path, store_root: Path, arm: str, seed: int, run_id: str, base_ms: int | None = None,
            workload_fn=None, workload_label="phase4de_original"):
    if arm not in ARMS:
        raise ValidationError("unknown resource arm")
    scope, frames, input_digest = (workload if workload_fn is None else workload_fn)(seed)
    if base_ms is None:
        base_ms = (int(time.time()) // 60 * 60 - 6 * 3600) * 1000
    timing_rows = []
    with PrometheusServer(executable, store_root) as server:
        process = psutil.Process(server.process.pid)
        rss_baseline = process.memory_info().rss
        cpu_start = process.cpu_times()
        peak = [rss_baseline]
        stop = threading.Event()

        def sample_rss():
            while not stop.wait(.05):
                try:
                    peak[0] = max(peak[0], process.memory_info().rss)
                except psutil.NoSuchProcess:
                    return

        sampler = threading.Thread(target=sample_rss, daemon=True)
        sampler.start()
        try:
            raw_bytes = compressed_bytes = accepted_samples = accepted_histograms = 0
            accepted_batches = []
            encoding_seconds = ingest_seconds = 0.0
            for frame_number, frame in enumerate(frames):
                timestamp_ms = base_ms + frame_number * SPACING_MS
                t0 = time.perf_counter()
                series = _series_for_frame(scope, frame, arm, timestamp_ms, base_ms - SPACING_MS)
                request = request_v2(series)
                compressed = snappy_block(request)
                encoding_seconds += time.perf_counter() - t0
                raw_bytes += len(request)
                compressed_bytes += len(compressed)
                planned_hist = len(SOURCES) if arm not in {"classic_aligned", "counter_200ms"} else 0
                planned_sample = len(series) if planned_hist == 0 else 0
                t0 = time.perf_counter()
                accepted = server.write_v2(compressed, planned_hist, planned_sample)
                ingest_seconds += time.perf_counter() - t0
                accepted_histograms += accepted["accepted_histograms"]
                accepted_samples += accepted["accepted_samples"]
                accepted_batches.append({"frame": frame_number, "status": accepted["http_status"],
                                         "accepted_histograms": accepted["accepted_histograms"],
                                         "accepted_samples": accepted["accepted_samples"]})
                (store_root / "accepted_batches.partial.json").write_text(json.dumps(accepted_batches, sort_keys=True))
            rss_post_ingest = process.memory_info().rss
            cpu_post_ingest = process.cpu_times()
            at = (base_ms + (FRAMES - 1) * SPACING_MS) / 1000
            primary, count_expr, coverage_expr = _expr(arm)
            first_value, first_ms, first_raw = _query_value(server, primary, at)
            _, _, coverage_raw = query(server.base, coverage_expr, at)
            coverage = coverage_from_response(coverage_raw, SOURCES)
            if coverage["reason"] != "COMPLETE":
                raise ValidationError("resource source coverage incomplete")
            count_value, _, count_raw = _query_value(server, count_expr, at)
            expected_count = len(SOURCES) * FRAMES * EVENTS_PER_SOURCE_FRAME
            if abs(count_value - expected_count) > 1e-9:
                raise AssertionError("resource count conservation failed")
            oracle_k = sum(r.latency_seconds <= Fraction(1, 5) for source in SOURCES for r in frames[-1][source])
            oracle_fraction = Fraction(oracle_k, expected_count)
            if arm in {"classic_aligned", "custom_uniform", "counter_200ms"} and abs(first_value - float(oracle_fraction)) > 1e-10:
                raise AssertionError("exact-boundary resource baseline disagrees with raw truth")
            status_tsdb, _, tsdb_status_raw = http_request(server.base, "/api/v1/status/tsdb")
            tsdb_status = json.loads(tsdb_status_raw) if status_tsdb == 200 else {"error": f"HTTP {status_tsdb}"}
            for i in range(5):
                _, elapsed, _ = _query_value(server, primary, at)
                timing_rows.append({"run_id": run_id, "arm": arm, "kind": "warmup", "index": i, "milliseconds": elapsed})
            timed_values = []
            for i in range(30):
                value, elapsed, _ = _query_value(server, primary, at)
                if abs(value - first_value) > 1e-10:
                    raise AssertionError("resource query value changed during repeat")
                timed_values.append(elapsed)
                timing_rows.append({"run_id": run_id, "arm": arm, "kind": "timed", "index": i, "milliseconds": elapsed})
            local_query = None
            local_query_value = None
            local_query_raw_response = None
            local_query_timings_ms = []
            if arm not in {"classic_aligned", "counter_200ms"}:
                local_query = ("sum(histogram_fraction(-Inf, 0.2, bench_latency_seconds) * "
                               "histogram_count(bench_latency_seconds)) / "
                               "sum(histogram_count(bench_latency_seconds))")
                local_query_value, local_first_ms, local_query_raw_response = _query_value(server, local_query, at)
                timing_rows.append({"run_id": run_id, "arm": arm, "kind": "local_first", "index": 0,
                                    "milliseconds": local_first_ms})
                for i in range(5):
                    _, elapsed, _ = _query_value(server, local_query, at)
                    timing_rows.append({"run_id": run_id, "arm": arm, "kind": "local_warmup", "index": i,
                                        "milliseconds": elapsed})
                for i in range(30):
                    value, elapsed, _ = _query_value(server, local_query, at)
                    if abs(value - local_query_value) > 1e-10:
                        raise AssertionError("local-order query value changed during repeat")
                    local_query_timings_ms.append(elapsed)
                    timing_rows.append({"run_id": run_id, "arm": arm, "kind": "local_timed", "index": i,
                                        "milliseconds": elapsed})
            accuracy_matrix = diagnostic_matrix(server, arm, scope, frames[-1], at)
            cpu_post_query = process.cpu_times()
            live_tsdb, block_poll_history = _wait_for_live_block(store_root / "tsdb")
            status, _, snapshot_body = http_request(server.base, "/api/v1/admin/tsdb/snapshot?skip_head=false", b"")
            if status != 200:
                raise ValidationError("TSDB snapshot failed")
            snapshot_name = json.loads(snapshot_body)["data"]["name"]
            snapshot_root = store_root / "tsdb" / "snapshots" / snapshot_name
            snapshot_bytes = _file_bytes(snapshot_root)
            if snapshot_bytes == 0:
                raise ValidationError("empty TSDB snapshot")
            tsdb = _tsdb_sizes(store_root / "tsdb")
            result = {"run_id": run_id, "arm": arm, "seed": seed, "workload_label": workload_label,
                      "input_sha256": input_digest,
                      "source_count": len(SOURCES), "frames": FRAMES, "new_events_per_source_frame": EVENTS_PER_SOURCE_FRAME,
                      "total_events": expected_count, "spacing_ms": SPACING_MS,
                      "base_timestamp_ms": base_ms, "query_timestamp_seconds": at,
                      "server_flags": server.args[3:], "protocol": "RW2 Snappy block",
                      "request_batches": FRAMES, "accepted_batches": accepted_batches,
                      "accepted_histograms": accepted_histograms, "accepted_samples": accepted_samples,
                      "payload_uncompressed_bytes": raw_bytes, "payload_snappy_bytes": compressed_bytes,
                      "encoding_wall_seconds": encoding_seconds, "ingestion_wall_seconds": ingest_seconds,
                      "rss_baseline_bytes": rss_baseline, "rss_post_ingest_bytes": rss_post_ingest,
                      "rss_sampled_peak_bytes": peak[0], "rss_sample_interval_seconds": .05,
                      "server_cpu_ingest_user_seconds": cpu_post_ingest.user - cpu_start.user,
                      "server_cpu_ingest_system_seconds": cpu_post_ingest.system - cpu_start.system,
                      "server_cpu_query_user_seconds": cpu_post_query.user - cpu_post_ingest.user,
                      "server_cpu_query_system_seconds": cpu_post_query.system - cpu_post_ingest.system,
                      "primary_query": primary, "count_query": count_expr, "coverage_query": coverage_expr,
                      "primary_value": first_value, "count_value": count_value,
                      "oracle_good": oracle_k, "oracle_total": expected_count,
                      "oracle_fraction": {"numerator": oracle_fraction.numerator, "denominator": oracle_fraction.denominator},
                      "point_minus_oracle": first_value - float(oracle_fraction),
                      "point_decision_q95": "PASS" if first_value >= .95 else "BREACH",
                      "oracle_decision_q95": "PASS" if oracle_fraction >= Fraction(95, 100) else "BREACH",
                      "first_primary_query_ms": first_ms,
                      "local_query": local_query, "local_query_value": local_query_value,
                      "local_query_first_raw_response": local_query_raw_response,
                      "local_query_timed_ms": local_query_timings_ms,
                      "local_query_timed_count": len(local_query_timings_ms),
                      "accuracy_matrix": accuracy_matrix,
                      "warmup_count": 5, "timed_query_count": 30,
                      "warm_p50_ms": statistics.median(timed_values),
                      "warm_p95_ms": sorted(timed_values)[math.ceil(.95 * len(timed_values)) - 1],
                      "query_output_cardinality": 1, "coverage": coverage,
                      "tsdb": tsdb, "live_tsdb_before_snapshot": live_tsdb,
                      "live_block_poll_history": block_poll_history,
                      "tsdb_status_response": tsdb_status,
                      "snapshot_logical_bytes_including_head_and_blocks": snapshot_bytes,
                      "first_query_raw_response": first_raw, "count_query_raw_response": count_raw,
                      "snapshot_raw_response": snapshot_body.decode(errors="replace")}
            return result, timing_rows
        finally:
            stop.set()
            sampler.join(timeout=1)


def run_repetitions(executable: Path, output_root: Path, seeds=(42, 43, 44), workload_fn=None,
                    workload_label="phase4de_original"):
    output_root.mkdir(parents=True, exist_ok=True)
    ledger = []
    timings = []
    for repeat, seed in enumerate(seeds):
        base_ms = (int(time.time()) // 60 * 60 - 6 * 3600) * 1000
        order = ARMS[repeat % len(ARMS):] + ARMS[:repeat % len(ARMS)]
        for arm in order:
            run_id = f"rep{repeat}-{arm}"
            root = output_root / run_id
            try:
                if workload_fn is None:
                    result, rows = run_arm(executable, root, arm, seed, run_id, base_ms)
                else:
                    result, rows = run_arm(executable, root, arm, seed, run_id, base_ms,
                                           workload_fn=workload_fn, workload_label=workload_label)
                ledger.append({"status": "PASS", **result})
                timings.extend(rows)
            except Exception as exc:
                partial_path = root / "accepted_batches.partial.json"
                partial_batches = json.loads(partial_path.read_text()) if partial_path.is_file() else []
                ledger.append({"run_id": run_id, "arm": arm, "seed": seed, "status": "FAILED",
                               "reason": type(exc).__name__ + ": " + str(exc),
                               "accepted_batches_before_failure": partial_batches,
                               "retry_policy": "no automatic retry"})
            (output_root / "RESOURCE_RESULTS.partial.json").write_text(json.dumps(ledger, indent=2, sort_keys=True))
    for seed in seeds:
        digests = {r["input_sha256"] for r in ledger if r["status"] == "PASS" and r["seed"] == seed}
        if len(digests) > 1:
            raise ValidationError("matched resource arms used different synthetic inputs")
    return {"version": "phase4de.v1", "arms": list(ARMS), "seeds": list(seeds),
            "workload_label": workload_label,
            "order_policy": "rotate arm order by replicate index", "runs": ledger,
            "failed_runs": sum(r["status"] != "PASS" for r in ledger)}, timings
