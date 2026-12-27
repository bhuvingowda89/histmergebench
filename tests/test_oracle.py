import json
import unittest
from dataclasses import replace
from fractions import Fraction

from histmergebench import Observation, Scope, SLOContract, SourceState, ValidationError, evaluate, evaluate_many
from histmergebench.model import exact, exploratory_grid, validate_disjoint
from histmergebench.oracle import OracleResult
from histmergebench.serialization import from_dict, fingerprint


def row(i, latency="150", source="A", **kw):
    return Observation("synthetic-phase4a", "synthetic", "scenario-1", "cohort-1", str(i), source,
                       latency, "ms", f"fixture:{i}", **kw)


def scope(states=(SourceState("A", "complete"), SourceState("B", "complete")), **kw):
    return Scope("synthetic-phase4a", "scenario-1", "cohort-1", "file_order", states, **kw)


def contract(t="300", q="0.95", unit="ms"):
    return SLOContract(f"t{t}q{q}", t, unit, q)


class OracleGoldenTests(unittest.TestCase):
    def test_phase3e_195_of_200(self):
        rows = [row(i, value, source) for i, (value, source) in enumerate(
            [("150", "A")] * 80 + [("280", "A")] * 20 +
            [("150", "B")] * 80 + [("240", "B")] * 15 + [("500", "B")] * 5)]
        a, b = evaluate_many(scope(), rows, [contract(q="0.95"), contract(q="0.99")])
        self.assertEqual((a.k, a.n, a.compliance, a.status), (195, 200, Fraction(39, 40), "PASS"))
        self.assertEqual((b.k, b.n, b.status), (195, 200, "BREACH"))
        self.assertEqual(a.input_fingerprint, evaluate(scope(), reversed(rows), contract(q="0.95")).input_fingerprint)

    def test_target_equality_and_breach(self):
        for k, expected in [(19, "PASS"), (18, "BREACH")]:
            rows = [row(i, "1" if i < k else "2") for i in range(20)]
            result = evaluate(scope((SourceState("A", "complete"),)), rows, contract("1"))
            self.assertEqual((result.k, result.n, result.status), (k, 20, expected))

    def test_exact_threshold_neighbors(self):
        rows = [row(0, "0.299999999999999999999999999999"), row(1, "0.3"),
                row(2, "0.300000000000000000000000000001")]
        rows = [replace(r, latency_unit="s") for r in rows]
        result = evaluate(scope((SourceState("A", "complete"),)), rows, contract("0.3", "0.666666666666666666666666666666", "s"))
        self.assertEqual((result.k, result.n, result.status), (2, 3, "PASS"))
        self.assertEqual(exact("3e-1", "s"), exact("300", "ms"))

    def test_edges_and_uneven_sources(self):
        s = scope()
        rows = [row(i, "0", "A") for i in range(99)] + [row(99, "1", "B")]
        self.assertEqual((evaluate(s, rows, contract("0", "0.99")).k, evaluate(s, rows, contract("0", "0.99")).status), (99, "PASS"))
        self.assertEqual(evaluate(s, rows, contract("0", "1")).status, "BREACH")
        self.assertEqual(evaluate(s, rows, contract("0", "0")).status, "PASS")
        self.assertEqual(evaluate(s, rows, contract("2", "1")).status, "PASS")
        self.assertEqual(evaluate(s, [row(0, "1")], contract("0", "0")).status, "PASS")
        self.assertEqual(evaluate(s, [row(0, "1")], contract("0", "1")).status, "BREACH")

    def test_empty_missing_unknown_and_zero_source(self):
        self.assertEqual(evaluate(scope(), [], contract()).status, "UNDEFINED_EMPTY")
        missing = scope((SourceState("A", "complete"), SourceState("B", "missing")))
        r = evaluate(missing, [row(0)], contract())
        self.assertEqual((r.status, r.k, r.n, r.compliance), ("UNDEFINED_INCOMPLETE", None, None, None))
        self.assertEqual(r.reason_code, "REQUIRED_SOURCE_INCOMPLETE")
        self.assertEqual(evaluate(scope(None), [row(0)], contract()).reason_code, "UNKNOWN_COMPLETENESS")
        self.assertEqual(evaluate(scope(None, complete_attestation=True), [row(0)], contract()).status, "PASS")
        self.assertEqual(evaluate(scope(), [row(0, source="A")], contract()).n, 1)  # B complete, zero requests

    def test_invalid_membership_and_identity(self):
        s = scope()
        with self.assertRaisesRegex(ValidationError, "duplicate observation"):
            evaluate(s, [row(0), replace(row(0), latency_text="200")], contract())
        with self.assertRaisesRegex(ValidationError, "duplicate observation"):
            evaluate(s, [row(0), row(0)], contract())
        with self.assertRaisesRegex(ValidationError, "unexpected source"):
            evaluate(s, [row(0, source="C")], contract())
        with self.assertRaisesRegex(ValidationError, "membership"):
            evaluate(s, [replace(row(0), scenario_id="other")], contract())
        with self.assertRaisesRegex(ValidationError, "missing source has observations"):
            evaluate(scope((SourceState("A", "missing"),)), [row(0)], contract())

    def test_invalid_values(self):
        for value in ("", "NaN", "Infinity", "-1", "abc", "1,2"):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                row(0, value)
        with self.assertRaises(ValidationError):
            row(0, 0.1)
        with self.assertRaises(ValidationError):
            replace(row(0), latency_unit="minutes")
        for t, q in [("-1", "0.95"), ("NaN", "0.95"), ("1", "1.01"), ("1", "-0.1"), ("1", "")]:
            with self.subTest(t=t, q=q), self.assertRaises(ValidationError):
                contract(t, q)
        with self.assertRaises(ValidationError):
            contract("1", 0.95)

    def test_temporal_boundaries(self):
        a = Scope("synthetic-phase4a", "scenario-1", "cohort-1", "time_window",
                  (SourceState("A", "complete"),), start_text="0", end_text="1", time_unit="s", time_origin="unix_epoch")
        b = replace(a, scope_id="cohort-2", start_text="1", end_text="2")
        validate_disjoint((a, b))
        at_start = row(0, timestamp_text="0", timestamp_unit="s", timestamp_semantics="event_time", timestamp_origin="unix_epoch")
        at_end = replace(row(1), timestamp_text="1", timestamp_unit="s", timestamp_semantics="event_time", timestamp_origin="unix_epoch")
        self.assertEqual(evaluate(a, [at_start], contract()).n, 1)
        with self.assertRaises(ValidationError):
            evaluate(a, [at_end], contract())
        self.assertEqual(evaluate(b, [replace(at_end, scope_id="cohort-2")], contract()).n, 1)
        with self.assertRaises(ValidationError):
            evaluate(a, [row(0)], contract())
        with self.assertRaises(ValidationError):
            evaluate(a, [replace(at_start, timestamp_origin="other_epoch")], contract())
        with self.assertRaises(ValidationError):
            validate_disjoint((a, replace(b, start_text="0.5")))
        with self.assertRaises(ValidationError):
            validate_disjoint((scope(), scope()))
        self.assertEqual(evaluate(scope(), [at_end], contract()).n, 1)  # timestamp does not make file-order chronological

    def test_serialization_and_grid(self):
        s, c, rows = scope(), contract(), [row(0)]
        result = evaluate(s, rows, c)
        self.assertEqual(result, OracleResult.from_dict(json.loads(result.to_json())))
        self.assertEqual(from_dict(Scope, json.loads(json.dumps(__import__('dataclasses').asdict(s)))), s)
        self.assertEqual(from_dict(Observation, json.loads(json.dumps(__import__('dataclasses').asdict(rows[0])))), rows[0])
        self.assertEqual(result.input_fingerprint, fingerprint(s, tuple(rows), c))
        self.assertNotEqual(result.input_fingerprint, evaluate(s, [replace(rows[0], latency_text="151")], c).input_fingerprint)
        self.assertEqual(len(exploratory_grid()), 10)
        self.assertNotIn("NaN", result.to_json())
