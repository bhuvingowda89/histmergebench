"""500 seeded bounded synthetic differential cases, seed 4052026."""

import random
import unittest
from dataclasses import replace
from fractions import Fraction

from histmergebench import Observation, Scope, SLOContract, SourceState, evaluate
from histmergebench.aggregate import downscale, merge_custom, merge_exponential
from histmergebench.decisions import evaluate_histogram_method
from histmergebench.estimators import estimate_snapshot
from histmergebench.histogram import encode_custom, encode_exponential, exp_boundary, exp_index


class Phase4BCProperties(unittest.TestCase):
    def test_500_seeded_count_bounds_and_coarsening(self):
        rng = random.Random(4052026)
        for case in range(500):
            scope = Scope("synthetic-property", "scenario", f"cohort-{case}", "file_order",
                          tuple(SourceState(s, "complete") for s in ("A", "B", "C")))
            n = rng.randrange(1, 31)
            values = [rng.randrange(0, 4001) for _ in range(n)]  # integer milliseconds, independent reference
            assignments = ["A" if rng.randrange(5) else "B" for _ in values]
            rows = tuple(Observation(scope.dataset_id, "synthetic", scope.scenario_id, scope.scope_id,
                                     str(i), assignments[i], str(v), "ms", f"case:{case}:raw:{i}")
                         for i, v in enumerate(values))
            t = rng.randrange(0, 4001)
            contract = SLOContract("target", str(t), "ms", "0.95")
            oracle = evaluate(scope, rows, contract)
            self.assertEqual((oracle.k, oracle.n), (sum(v <= t for v in values), n))
            layout_a = tuple(Fraction(x, 1000) for x in (0, 200, 400, 800, 2000, 4000))
            layout_b = tuple(Fraction(x, 1000) for x in (0, 200, 300, 400, 800, 2000, 4000))
            layouts = {"A": layout_a, "B": layout_b, "C": layout_a}
            custom = tuple(encode_custom(scope, s, (r for r in rows if r.source_id == s), layouts[s], f"custom-{s}")
                           for s in ("A", "B", "C"))
            self.assertEqual(sum(s.n for s in custom), n)
            self.assertEqual(sum((s.sum_seconds for s in custom), Fraction(0)), Fraction(sum(values), 1000))
            for source, hist in zip(("A", "B", "C"), custom):
                local_values = [v for v, assignment in zip(values, assignments) if assignment == source]
                expected = [sum(v == 0 for v in local_values)]
                for lower, upper in zip((0, 200, 400, 800, 2000), (200, 400, 800, 2000, 4000)) if source != "B" else zip((0, 200, 300, 400, 800, 2000), (200, 300, 400, 800, 2000, 4000)):
                    expected.append(sum(lower < v <= upper for v in local_values))
                expected.append(sum(v > 4000 for v in local_values))
                self.assertEqual(hist.counts, tuple(expected))
            shuffled = list(rows)
            rng.shuffle(shuffled)
            shuffled_a = encode_custom(scope, "A", (r for r in shuffled if r.source_id == "A"), layout_a, "custom-A")
            self.assertEqual(custom[0], shuffled_a)
            merged = merge_custom(custom)
            self.assertEqual(merged.sum_seconds, Fraction(sum(values), 1000))
            associated = merge_custom((merge_custom(custom[:2]), custom[2]))
            self.assertEqual((merged.layout, merged.counts, merged.n), (associated.layout, associated.counts, associated.n))
            self.assertEqual(merge_custom(tuple(reversed(custom))).counts, merged.counts)
            local = evaluate_histogram_method(scope, custom, contract, "custom-local", "local", oracle)
            combined = evaluate_histogram_method(scope, custom, contract, "custom-merge", "merge", oracle)
            self.assertTrue(local.lower <= oracle.compliance <= local.upper)
            self.assertTrue(combined.lower <= oracle.compliance <= combined.upper)
            self.assertLessEqual(local.upper - local.lower, combined.upper - combined.lower)
            for result in (local, combined):
                if result.bound_decision in {"PASS", "BREACH"}:
                    self.assertEqual(result.bound_decision, oracle.status)
            larger = SLOContract("larger", str(min(t + 1, 4000)), "ms", "0.95")
            low_est, high_est = estimate_snapshot(merged, contract), estimate_snapshot(merged, larger)
            self.assertLessEqual(low_est.lower_count, high_est.lower_count)
            self.assertLessEqual(low_est.upper_count, high_est.upper_count)
            same = tuple(encode_custom(scope, s, (r for r in rows if r.source_id == s), layout_a, s) for s in ("A", "B", "C"))
            same_local = evaluate_histogram_method(scope, same, contract, "same-local", "local", oracle)
            same_merge = evaluate_histogram_method(scope, same, contract, "same-merge", "merge", oracle)
            self.assertAlmostEqual(same_local.point, same_merge.point, delta=1e-10)
            reassigned = tuple(replace(r, source_id=("A" if i % 2 else "B")) for i, r in enumerate(rows))
            self.assertEqual(evaluate(scope, reassigned, contract).k, oracle.k)
            exp = tuple(encode_exponential(scope, s, (r for r in rows if r.source_id == s), 4 if s == "A" else 1, f"exp-{s}")
                        for s in ("A", "B", "C"))
            exp_merged = merge_exponential(exp)
            self.assertEqual(exp_merged.n, n)
            self.assertEqual(exp_merged.sum_seconds, Fraction(sum(values), 1000))
            self.assertEqual(sum((s.sum_seconds for s in exp), Fraction(0)), Fraction(sum(values), 1000))
            exp_result = evaluate_histogram_method(scope, exp, contract, "exp-merge", "merge", oracle)
            self.assertTrue(exp_result.lower <= oracle.compliance <= exp_result.upper)
            exp_low, exp_high = estimate_snapshot(exp_merged, contract), estimate_snapshot(exp_merged, larger)
            self.assertLessEqual(exp_low.lower_count, exp_high.lower_count)
            self.assertLessEqual(exp_low.upper_count, exp_high.upper_count)
            if exp_result.bound_decision in {"PASS", "BREACH"}:
                self.assertEqual(exp_result.bound_decision, oracle.status)
            self.assertEqual(downscale(exp[0], 1).counts,
                             encode_exponential(scope, "A", (r for r in rows if r.source_id == "A"), 1, "direct").counts)
            self.assertEqual(downscale(exp[0], 1).sum_seconds, exp[0].sum_seconds)
            positive = next((v for v in values if v > 0), None)
            if positive is not None:
                value = Fraction(positive, 1000)
                reference = next(i for i in range(-256, 257) if exp_boundary(i, 1) >= value)
                self.assertEqual(exp_index(value, 1), reference)
