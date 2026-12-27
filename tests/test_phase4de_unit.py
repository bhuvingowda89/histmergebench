import json
import unittest
from fractions import Fraction

from histmergebench import Observation, Scope, SLOContract, SourceState
from histmergebench.engine import coverage_from_response, parse_query_response
from histmergebench.histogram import encode_custom, encode_exponential
from histmergebench.migration import (Event, Window, coverage_check, decimal_seconds,
                                      planned_migration_matrix, select_events, select_range_samples, window_oracle)
from histmergebench.model import ValidationError
from histmergebench.remote_write import Series, histogram_message, labels, request_v2, snappy_block, varint, zigzag
from scripts.generate_phase4de_migration_plan import build as build_migration_plan
from scripts.run_phase4de_engine import make_live_inputs


def scope_rows():
    scope = Scope("synthetic-4de", "case", "cohort", "file_order", (SourceState("A", "complete"),))
    rows = [Observation(scope.dataset_id, "synthetic", scope.scenario_id, scope.scope_id,
                        str(i), "A", value, "s", f"synthetic:{i}")
            for i, value in enumerate(("0", "0.15", "0.3", "0.5"))]
    return scope, rows


def api(result, status="success", result_type="vector", warnings=None, infos=None):
    return json.dumps({"status": status, "data": {"resultType": result_type, "result": result},
                       "warnings": warnings or [], "infos": infos or []}).encode()


class Phase4DEUnitTests(unittest.TestCase):
    def test_unsupported_counter_rows_do_not_crash_migration_summary(self):
        from scripts.run_phase4de_engine import migration_discrepancies
        rows = [{"case_id": "fixed_matrix", "method_id": "counter_200ms",
                 "status": "UNSUPPORTED_FIXED_COUNTER"},
                {"engine": {"case_id": "mixed_merge", "status": "NO_SERIES", "value": None}}]
        self.assertEqual(migration_discrepancies(rows, {"mixed_merge": ("NO_SERIES", None)}), [])
        self.assertEqual(len(rows), 2)

    def test_completion_migration_materialization(self):
        from scripts.run_phase4de_migration import _history_events, materialize
        from histmergebench.migration import planned_migration_matrix
        for spec in planned_migration_matrix():
            series, schedule, times = materialize(spec["scenario_id"], 1700000000000)
            self.assertTrue(request_v2(series))
            self.assertEqual(times["post"] - times["pre"], 120000)
            self.assertIn("A", schedule)
            self.assertIn("B", schedule)
        _, duplicate, _ = materialize("new_label_duplicate", 1700000000000)
        self.assertEqual(len(duplicate["A:new"]), 2)
        _, missing, times = materialize("new_label_missing", 1700000000000)
        self.assertNotIn(times["during"], missing["B"])
        self.assertIn(("new_label_missing:during:A:0", "0.31"),
                      _history_events("new_label_missing", "A", "during"))

    def test_completion_differential_cohort_plan(self):
        from scripts.run_phase4de_differential import cohort, encoded_series, remap_plan
        from scripts.run_phase4de_engine import method_queries
        digests = []
        for index in range(30):
            scope, rows, contract, sources = cohort(index)
            self.assertIn(len(sources), (2, 8))
            self.assertGreater(len(rows), 0)
            series = encoded_series(index, scope, rows, sources, 1700000000000)
            digests.append(len(request_v2(series)))
            plan = remap_plan(method_queries("counter_200ms", contract.threshold_seconds),
                              index, "counter_200ms")
            self.assertEqual(plan is None, contract.threshold_seconds != Fraction(1, 5))
        self.assertEqual(len(digests), 30)
        first_scope, first_rows, _, first_sources = cohort(0)
        self.assertEqual(request_v2(encoded_series(0, first_scope, first_rows, first_sources, 1700000000000)),
                         request_v2(encoded_series(0, first_scope, first_rows, first_sources, 1700000000000)))

    def test_remote_write_v2_custom_and_exp_fields(self):
        scope, rows = scope_rows()
        custom = encode_custom(scope, "A", rows, (Fraction(0), Fraction(1, 5), Fraction(2, 5)), "test")
        exp = encode_exponential(scope, "A", rows, 3, "test")
        custom_bytes = histogram_message(custom, 1700000000000)
        exp_bytes = histogram_message(exp, 1700000000000)
        self.assertIn(varint(16 << 3 | 2), custom_bytes)  # custom_values packed field
        self.assertNotIn(varint(16 << 3 | 2), exp_bytes)
        self.assertIn(varint(11 << 3 | 2), custom_bytes)  # positive span
        self.assertIn(varint(12 << 3 | 2), custom_bytes)  # deltas
        request = request_v2((Series(labels(__name__="bench_latency_seconds", src="A"),
                                     histograms=((1700000000000, custom),), metric_type=3),))
        self.assertTrue(request)
        self.assertTrue(snappy_block(request))
        self.assertEqual(zigzag(-53), 105)
        with self.assertRaises(ValidationError):
            histogram_message(custom, -1)

    def test_engine_parser_negative_and_coverage(self):
        contract = SLOContract("slo", "0.3", "s", "0.95")
        kwargs = dict(engine_version="3.17.0", case_id="case", method_id="merge", query_id="q",
                      source_ids=("A", "B"), contract=contract)
        result = parse_query_response(api([{"metric": {}, "value": [1, "0.975"]}], warnings=["actual warning"], infos=["actual info"]),
                                      200, returned_source_ids=("A", "B"), **kwargs)
        self.assertEqual((result.status, result.point_decision, result.value, result.warnings, result.infos),
                         ("VALUE", "PASS", .975, ("actual warning",), ("actual info",)))
        self.assertEqual(parse_query_response(api([]), 200, returned_source_ids=("A", "B"), **kwargs).status, "NO_SERIES")
        self.assertEqual(parse_query_response(api([{"metric": {}, "value": [1, "NaN"]}]), 200, returned_source_ids=("A", "B"), **kwargs).status, "NAN")
        self.assertEqual(parse_query_response(api([{"metric": {}, "value": [1, "+Inf"]}]), 200, returned_source_ids=("A", "B"), **kwargs).status, "INF")
        self.assertEqual(parse_query_response(api([{"metric": {}, "value": [1, "1"]}]), 200, returned_source_ids=("A",), **kwargs).status, "INCOMPLETE_COVERAGE")
        self.assertEqual(parse_query_response(api([{"metric": {}, "value": [1, "1"]}]), 200, **kwargs).status, "INCOMPLETE_COVERAGE")
        self.assertEqual(parse_query_response(api([{"metric": {}, "value": [1, "1"]}, {"metric": {}, "value": [1, "2"]}]), 200, returned_source_ids=("A", "B"), **kwargs).status, "MULTI_SERIES")
        self.assertEqual(parse_query_response(None, None, transport_reason="TIMEOUT", **kwargs).status, "TIMEOUT")
        self.assertEqual(parse_query_response(b"bad", 200, **kwargs).status, "ERROR")
        coverage = coverage_from_response(api([{"metric": {"src": "A"}, "value": [1, "0"]},
                                              {"metric": {"src": "B"}, "value": [1, "2"]}]), ("A", "B"))
        self.assertEqual(coverage["reason"], "COMPLETE")
        self.assertEqual(coverage_from_response(api([{"metric": {"src": "A"}, "value": [1, "1"]}]), ("A", "B"))["reason"], "MISSING_SOURCE_LABEL")
        self.assertEqual(coverage_from_response(api([{"metric": {"src": "A"}, "value": [1, "1"]},
                                                    {"metric": {"src": "A"}, "value": [1, "1"]}]), ("A", "B"))["reason"], "DUPLICATE_SOURCE_LABEL")

    def test_temporal_half_open_and_coverage(self):
        events = (Event("e0", "A", Fraction(0), "0.1"),
                  Event("e1", "A", Fraction(1), "0.2"),
                  Event("e2", "B", Fraction(2), "0.3"))
        left = Window("left", Fraction(0), Fraction(1), "pre")
        right = Window("right", Fraction(1), Fraction(2), "during")
        self.assertEqual([e.event_id for e in select_events(events, left)], ["e0"])
        self.assertEqual([e.event_id for e in select_events(events, right)], ["e1"])
        self.assertEqual(select_range_samples(((Fraction(0), 0), (Fraction(1), 1), (Fraction(2), 2)), Fraction(2), Fraction(1)), ((Fraction(2), 2),))
        contract = SLOContract("slo", "0.2", "s", "1")
        _, rows, truth = window_oracle("synthetic", "scenario", right, events, contract, ("A", "B"))
        self.assertEqual((len(rows), truth.k, truth.n, truth.status), (1, 1, 1, "PASS"))
        self.assertEqual(coverage_check(("e0", "e1"), ("e0", "e1"))["reason"], "COMPLETE")
        self.assertEqual(coverage_check(("e0", "e1"), ("e0",))["reason"], "MISSING_COVERAGE")
        self.assertEqual(coverage_check(("e0", "e1"), ("e0", "e0", "e1"))["reason"], "DUPLICATE_COVERAGE")
        self.assertEqual(coverage_check(("e0", "e1"), ("e0", "e1", "foreign"))["reason"], "UNKNOWN_COVERAGE")
        self.assertEqual(decimal_seconds(Fraction(1, 8)), "0.125")
        with self.assertRaises(ValidationError):
            decimal_seconds(Fraction(1, 3))
        self.assertGreaterEqual(len(planned_migration_matrix()), 14)

    def test_full_planned_window_ledger_and_live_input_generation(self):
        first = build_migration_plan()
        second = build_migration_plan()
        self.assertEqual(json.dumps(first, sort_keys=True), json.dumps(second, sort_keys=True))
        self.assertEqual(first["summary"]["planned_windows"], 42)
        self.assertEqual(first["summary"]["oracle_pass"] + first["summary"]["oracle_breach"] +
                         first["summary"]["oracle_undefined_empty"], 42)
        self.assertEqual(first["summary"]["coverage_duplicate"], 1)
        self.assertEqual(first["summary"]["coverage_missing"], 2)
        self.assertTrue(all(r["engine_status"] == "BLOCKED_NOT_EXECUTED" for r in first["windows"]))
        series, scopes, timestamps = make_live_inputs(1700000000000)
        self.assertEqual((len(series), sum(len(s.histograms) for s in series), sum(len(s.samples) for s in series)),
                         (79, 41, 40))
        self.assertEqual(len(request_v2(series)), len(request_v2(make_live_inputs(1700000000000)[0])))
