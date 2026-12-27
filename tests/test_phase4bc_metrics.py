import unittest
from fractions import Fraction

from histmergebench import Observation, Scope, SLOContract, SourceState, ValidationError, evaluate
from histmergebench.benchmark import run_batch
from histmergebench.decisions import MethodResult
from histmergebench.metrics import summarize, summarize_method
from histmergebench.serialization import canonical_json


def oracle_for(truth):
    scope = Scope("synthetic-metrics", "scenario", "cohort", "file_order", (SourceState("A", "complete"),))
    contract = SLOContract("c", "0.5", "s", "0.5")
    rows = [] if truth == "EMPTY" else [Observation(scope.dataset_id, "synthetic", scope.scenario_id,
                                                      scope.scope_id, "1", "A", "0" if truth == "PASS" else "1",
                                                      "s", "synthetic-row:1")]
    return evaluate(scope, rows, contract)


def method(truth, point, decision, lower, upper, bound):
    oracle = oracle_for(truth)
    return MethodResult(oracle.dataset_id, oracle.scenario_id, oracle.scope_id, "default", oracle.contract_id,
                        "demo", ("synthetic:fixture",), oracle.n, point, lower, upper, decision, bound,
                        "HAND_CASE", False, 1, 2, oracle.source_status, oracle)


class Phase4BCMetricsTests(unittest.TestCase):
    def test_independent_denominators_and_null_rates(self):
        items = (
            method("PASS", .1, "BREACH", Fraction(0), Fraction(1), "INDETERMINATE"),
            method("PASS", 1.0, "PASS", Fraction(1), Fraction(1), "PASS"),
            method("BREACH", 1.0, "PASS", Fraction(0), Fraction(1), "INDETERMINATE"),
            method("BREACH", 0.0, "BREACH", Fraction(0), Fraction(0), "BREACH"),
            method("PASS", None, "UNAVAILABLE", Fraction(0), Fraction(1), "INDETERMINATE"),
            method("BREACH", None, "UNAVAILABLE", None, None, "UNAVAILABLE"),
            method("EMPTY", None, "UNAVAILABLE", None, None, "UNAVAILABLE"),
        )
        summary = summarize_method(items, planned=8, invalid_failed=1)
        self.assertEqual((summary["planned"], summary["invalid_failed"], summary["oracle_undefined"],
                          summary["M_defined_oracle"], summary["point_decided"], summary["point_unavailable"]),
                         (8, 1, 1, 6, 4, 2))
        self.assertEqual((summary["false_breach"], summary["missed_breach"], summary["disagreement"]), (1, 1, 2))
        self.assertEqual(summary["false_breach_rate_all_oracle_pass"], 1 / 3)
        self.assertEqual(summary["false_breach_rate_decided_oracle_pass"], 1 / 2)
        self.assertEqual(summary["missed_breach_rate_all_oracle_breach"], 1 / 3)
        self.assertEqual(summary["missed_breach_rate_decided_oracle_breach"], 1 / 2)
        self.assertEqual((summary["disagreement_rate_all_defined"], summary["disagreement_rate_decided"],
                          summary["point_coverage"]), (2 / 6, 2 / 4, 4 / 6))
        self.assertEqual((summary["bound_decided"], summary["bound_indeterminate"], summary["bound_unavailable"]), (2, 3, 1))
        self.assertEqual((summary["numeric_estimates"], summary["bounded_cases"], summary["containment_violations"]), (4, 5, 0))
        self.assertAlmostEqual(summary["point_mae_percentage_points"], 47.5)
        self.assertAlmostEqual(summary["point_signed_bias_percentage_points"], 2.5)
        self.assertAlmostEqual(summary["mean_bound_width_percentage_points"], 60)
        empty = summarize_method((items[-1],))
        for key in ("false_breach_rate_all_oracle_pass", "missed_breach_rate_all_oracle_breach",
                    "disagreement_rate_all_defined", "point_coverage", "point_mae_percentage_points",
                    "mean_bound_width_percentage_points"):
            self.assertIsNone(empty[key])
        with self.assertRaises(ValidationError):
            summarize_method(items, planned=7, invalid_failed=1)

    def test_batch_gate_and_deterministic_summary(self):
        s1 = Scope("synthetic-metrics", "scenario", "one", "file_order", (SourceState("A", "complete"),))
        s2 = Scope("synthetic-metrics", "scenario", "two", "file_order", (SourceState("A", "complete"),))
        a = Observation(s1.dataset_id, "synthetic", s1.scenario_id, s1.scope_id, "request", "A", "0.1", "s", "raw:one")
        b = Observation(s2.dataset_id, "synthetic", s2.scenario_id, s2.scope_id, "request2", "A", "0.2", "s", "raw:two")
        contract = SLOContract("c", "0.2", "s", "0.95")
        cases = run_batch(((s1, (a,)), (s2, (b,))), (contract,))
        self.assertEqual(len(cases), 2)
        first = summarize(cases)
        self.assertEqual(canonical_json(first), canonical_json(summarize(cases)))
        self.assertTrue(first["scenario_contract_method"])
        with self.assertRaisesRegex(ValidationError, "provenance repeated"):
            run_batch(((s1, (a,)), (s2, (Observation(s2.dataset_id, "synthetic", s2.scenario_id,
                                                     s2.scope_id, "new", "A", "0.2", "s", "raw:one"),))), (contract,))
