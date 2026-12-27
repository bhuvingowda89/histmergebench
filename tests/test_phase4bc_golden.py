import math
import unittest
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction

from histmergebench import Observation, Scope, SLOContract, SourceState, evaluate
from histmergebench.aggregate import IncompatibleMerge, downscale, merge_native
from histmergebench.benchmark import COUNTER_THRESHOLD, encode_counter, run_batch
from histmergebench.decisions import bound_decision, evaluate_histogram_method, point_decision
from histmergebench.estimators import estimate_snapshot
from histmergebench.histogram import (Snapshot, custom_from_cumulative, custom_layout_ms,
                                      encode_custom, encode_exponential, exp_boundary, exp_index)
from histmergebench.model import ValidationError, exact, exploratory_grid


def setup(groups, sources=("A", "B")):
    scope = Scope("synthetic-4bc", "golden", "cohort-1", "file_order",
                  tuple(SourceState(s, "complete") for s in sources))
    rows = []
    for source, latency, count in groups:
        for _ in range(count):
            i = len(rows)
            rows.append(Observation(scope.dataset_id, "synthetic", scope.scenario_id, scope.scope_id,
                                    str(i), source, latency, "s", f"synthetic:{i}"))
    return scope, tuple(rows)


class Phase4BCGoldenTests(unittest.TestCase):
    def test_golden_a_phase3e_conformance(self):
        scope, rows = setup((("A", "0.15", 80), ("A", "0.28", 20),
                             ("B", "0.15", 80), ("B", "0.24", 15), ("B", "0.5", 5)))
        a = tuple(Fraction(x) for x in ("0", "0.2", "0.3", "0.4"))
        b = tuple(Fraction(x) for x in ("0", "0.2", "0.25", "0.4"))
        snapshots = (encode_custom(scope, "A", (r for r in rows if r.source_id == "A"), a, "synthetic-A"),
                     encode_custom(scope, "B", (r for r in rows if r.source_id == "B"), b, "synthetic-B"))
        merged = merge_native(snapshots)
        self.assertEqual(merged.layout, tuple(Fraction(x) for x in ("0", "0.2", "0.4")))
        self.assertEqual((merged.n, merged.counts), (200, (0, 160, 35, 5)))
        self.assertEqual(merged.component_sources, ("A", "B"))
        with self.assertRaisesRegex(ValidationError, "more than once"):
            merge_native((merged, snapshots[0]))
        for q, oracle_status, merge_status, merge_bound, local_status, local_bound in (
            ("0.95", "PASS", "BREACH", "INDETERMINATE", "PASS", "PASS"),
            ("0.99", "BREACH", "BREACH", "BREACH", "BREACH", "BREACH"),
        ):
            contract = SLOContract("golden-" + q, "0.3", "s", q)
            oracle = evaluate(scope, rows, contract)
            m = evaluate_histogram_method(scope, snapshots, contract, "hetero-merge", "merge", oracle)
            l = evaluate_histogram_method(scope, snapshots, contract, "hetero-local", "local", oracle)
            self.assertEqual((oracle.k, oracle.n, oracle.status), (195, 200, oracle_status))
            self.assertAlmostEqual(m.point, 0.8875, places=12)
            self.assertEqual((m.lower, m.upper, m.point_decision, m.bound_decision),
                             (Fraction(4, 5), Fraction(39, 40), merge_status, merge_bound))
            self.assertAlmostEqual(l.point, 0.975, places=12)
            self.assertEqual((l.lower, l.upper, l.point_decision, l.bound_decision),
                             (Fraction(39, 40), Fraction(39, 40), local_status, local_bound))
            aligned = tuple(encode_custom(scope, s, (r for r in rows if r.source_id == s),
                                          tuple(Fraction(x) for x in ("0", "0.2", "0.3", "0.4")), s) for s in ("A", "B"))
            self.assertAlmostEqual(evaluate_histogram_method(scope, aligned, contract, "aligned", "merge", oracle).point, .975)

    def test_golden_b_missed_breach_and_abstention(self):
        scope, rows = setup((("A", "0.15", 94), ("A", "0.31", 6)), ("A",))
        contract = SLOContract("miss", "0.3", "s", "0.95")
        hist = encode_custom(scope, "A", rows, tuple(Fraction(x) for x in ("0", "0.2", "0.4")), "golden-b")
        oracle = evaluate(scope, rows, contract)
        method = evaluate_histogram_method(scope, (hist,), contract, "local", "local", oracle)
        self.assertEqual((oracle.k, oracle.n, oracle.status), (94, 100, "BREACH"))
        self.assertAlmostEqual(method.point, .97, places=12)
        self.assertEqual((method.point_decision, method.lower, method.upper, method.bound_decision),
                         ("PASS", Fraction(94, 100), Fraction(1), "INDETERMINATE"))

    def test_custom_zero_edges_overflow_and_cumulative(self):
        scope, rows = setup((("A", "0", 1), ("A", "0.2", 1), ("A", "0.2000000000000001", 1),
                             ("A", "0.5", 1)), ("A",))
        layout = (Fraction(0), Fraction(1, 5), Fraction(2, 5))
        hist = encode_custom(scope, "A", rows, layout, "edges")
        self.assertEqual(hist.counts, (1, 1, 1, 1))
        self.assertEqual((hist.occupied_bins, hist.logical_boundaries), (4, 4))
        self.assertEqual(hist.cumulative(), (1, 2, 3, 4))
        self.assertEqual(custom_from_cumulative(scope, "A", layout, hist.cumulative(), "roundtrip", hist.sum_seconds).counts, hist.counts)
        self.assertEqual(estimate_snapshot(hist, SLOContract("zero", "0", "s", "1")).lower_count, 1)
        zero_contract = SLOContract("zero-q0", "0", "s", "0")
        zero_oracle = evaluate(scope, rows, zero_contract)
        zero_method = evaluate_histogram_method(scope, (hist,), zero_contract, "zero", "local", zero_oracle)
        self.assertEqual((zero_method.point_decision, zero_method.bound_decision), ("PASS", "PASS"))
        one_contract = SLOContract("zero-q1", "0", "s", "1")
        one_method = evaluate_histogram_method(scope, (hist,), one_contract, "zero", "local", evaluate(scope, rows, one_contract))
        self.assertEqual((one_method.point_decision, one_method.bound_decision), ("BREACH", "BREACH"))
        exact_edge = estimate_snapshot(hist, SLOContract("edge", "0.2", "s", "1"))
        self.assertEqual((exact_edge.lower_count, exact_edge.upper_count), (2, 2))
        overflow = estimate_snapshot(hist, SLOContract("overflow", "0.45", "s", "0.95"))
        self.assertIsNone(overflow.point)
        self.assertEqual((overflow.lower_count, overflow.upper_count), (3, 4))
        self.assertEqual((point_decision(overflow.point, Fraction(0)), bound_decision(overflow.lower, overflow.upper, Fraction(1))),
                         ("UNAVAILABLE", "INDETERMINATE"))

    def test_exp_boundaries_and_downscale(self):
        scope, _ = setup((), ("A",))
        for schema in (1, 2, 3, 4):
            for index in (-2 * (1 << schema), -1, 0, 1, 2 * (1 << schema)):
                edge = exp_boundary(index, schema)
                below = Fraction.from_float(math.nextafter(float(edge), -math.inf))
                above = Fraction.from_float(math.nextafter(float(edge), math.inf))
                self.assertEqual(exp_index(edge, schema), index)
                self.assertEqual(exp_index(below, schema), index)
                self.assertEqual(exp_index(above, schema), index + 1)
        values = ("0", "0.5", "1", "1.1", "2", "2.1", "4")
        rows = tuple(Observation(scope.dataset_id, "synthetic", scope.scenario_id, scope.scope_id,
                                 str(i), "A", v, "s", f"synthetic:{i}") for i, v in enumerate(values))
        high = encode_exponential(scope, "A", rows, 4, "high")
        for schema in (1, 2, 3):
            self.assertEqual(downscale(high, schema).counts, encode_exponential(scope, "A", rows, schema, "direct").counts)
        self.assertEqual((high.n, high.zero_count, high.sum_seconds), (7, 1, sum((Fraction(v) for v in values), Fraction(0))))
        with self.assertRaises(ValidationError):
            exp_index(Fraction(1, 1 << 129), 1)

    def test_missing_zero_weight_mixed_and_counter(self):
        scope, rows = setup((("A", "0.1", 9), ("A", "0.5", 1)), ("A", "B"))
        contract = SLOContract("weighted", "0.2", "s", "0.9")
        oracle = evaluate(scope, rows, contract)
        a = encode_custom(scope, "A", rows, (Fraction(0), Fraction(1, 5), Fraction(1)), "a")
        b = encode_exponential(scope, "B", (), 1, "b-zero")
        local = evaluate_histogram_method(scope, (a, b), contract, "mixed-local", "local", oracle)
        merge = evaluate_histogram_method(scope, (a, b), contract, "mixed-merge", "merge", oracle)
        self.assertEqual((local.n, local.point_decision, local.lower, local.upper), (10, "PASS", Fraction(9, 10), Fraction(9, 10)))
        self.assertEqual((merge.point_decision, merge.bound_decision, merge.reason),
                         ("UNAVAILABLE", "UNAVAILABLE", "MIXED_FAMILY_MERGE_UNAVAILABLE"))
        with self.assertRaises(IncompatibleMerge):
            merge_native((a, b))
        missing = replace(scope, source_states=(SourceState("A", "complete"), SourceState("B", "missing")))
        unknown = evaluate(missing, rows, contract)
        self.assertEqual(evaluate_histogram_method(missing, (a,), contract, "local", "local", unknown).point_decision, "UNAVAILABLE")
        cases = run_batch(((scope, rows),), (contract, SLOContract("other", "0.3", "s", "0.9")))
        counter = next(m for m in cases[0]["methods"] if m.method_id == "counter_200ms")
        other = next(m for m in cases[1]["methods"] if m.method_id == "counter_200ms")
        self.assertEqual((counter.point, counter.point_decision, counter.lower), (.9, "PASS", Fraction(9, 10)))
        self.assertEqual((other.point_decision, other.reason), ("UNAVAILABLE", "COUNTER_THRESHOLD_UNSUPPORTED"))

    def test_invalid_snapshot_counts_and_layout(self):
        scope, rows = setup((("A", "0.1", 1),), ("A",))
        hist = encode_custom(scope, "A", rows, (Fraction(0), Fraction(1, 5)), "valid")
        for change in ({"counts": (0, -1, 2)}, {"n": 2}, {"layout": (Fraction(0), Fraction(0))},
                       {"counts": (0, 1)}, {"zero_count": 1}):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                replace(hist, **change)
        with self.assertRaises(ValidationError):
            custom_from_cumulative(scope, "A", hist.layout, (1, 0, 1), "bad")

    def test_fixed_matrix_and_aligned_grid(self):
        scope, rows = setup((("A", "0.15", 80), ("A", "0.28", 20),
                             ("B", "0.15", 80), ("B", "0.24", 15), ("B", "0.5", 5)))
        cases = run_batch(((scope, rows),), exploratory_grid())
        self.assertEqual(len(cases), 10)
        self.assertTrue(all(len(case["methods"]) == 18 for case in cases))
        ids = {m.method_id for m in cases[0]["methods"]}
        for schema in (1, 2, 3, 4):
            self.assertIn(f"uniform_exp_s{schema}_merge", ids)
            self.assertIn(f"uniform_exp_s{schema}_local", ids)
        for case in cases:
            aligned = next(m for m in case["methods"] if m.method_id == "aligned_classic_cumulative")
            self.assertEqual((aligned.lower, aligned.upper),
                             (case["oracle"].compliance, case["oracle"].compliance))
            self.assertAlmostEqual(aligned.point, float(case["oracle"].compliance), places=12)
            uniform_merge = next(m for m in case["methods"] if m.method_id == "uniform_custom_merge")
            uniform_local = next(m for m in case["methods"] if m.method_id == "uniform_custom_local")
            self.assertAlmostEqual(uniform_merge.point, uniform_local.point, delta=1e-10)
            mixed_merge = next(m for m in case["methods"] if m.method_id == "mixed_custom_exp_merge")
            mixed_local = next(m for m in case["methods"] if m.method_id == "mixed_custom_exp_local")
            self.assertEqual((mixed_merge.point_decision, mixed_merge.bound_decision), ("UNAVAILABLE", "UNAVAILABLE"))
            self.assertIn(mixed_local.point_decision, {"PASS", "BREACH"})
            counter = next(m for m in case["methods"] if m.method_id == "counter_200ms")
            if case["contract_id"].startswith("t200ms"):
                self.assertEqual(counter.lower, case["oracle"].compliance)
            else:
                self.assertEqual(counter.reason, "COUNTER_THRESHOLD_UNSUPPORTED")

    def test_only_zero_and_infinity_common(self):
        scope, rows = setup((("A", "0", 1), ("A", "0.1", 1), ("B", "0.3", 1)))
        a = encode_custom(scope, "A", (r for r in rows if r.source_id == "A"), (Fraction(0), Fraction(1, 5)), "a")
        b = encode_custom(scope, "B", (r for r in rows if r.source_id == "B"), (Fraction(0), Fraction(2, 5)), "b")
        merged = merge_native((a, b))
        self.assertEqual((merged.layout, merged.counts, merged.cumulative()), ((Fraction(0),), (1, 2), (1, 3)))

