"""Synthetic-only regressions for the seven independent Phase 4A audit findings."""

import copy
import json
import unittest
from dataclasses import asdict, replace
from fractions import Fraction

from histmergebench import Observation, Scope, SLOContract, SourceState, ValidationError, evaluate, evaluate_batch
from histmergebench.model import validate_batch
from histmergebench.oracle import OracleResult
from histmergebench.serialization import canonical_json, fingerprint, from_dict, model_to_dict


S = Scope("synthetic-r1", "scenario", "cohort-1", "file_order",
          (SourceState("A", "complete"), SourceState("B", "complete")))
C = SLOContract("slo", "300", "ms", "0.95")


def row(i="1", latency="200", scope_id="cohort-1", source="A", provenance=None, role="synthetic", **kwargs):
    return Observation("synthetic-r1", role, "scenario", scope_id, i, source, latency, "ms",
                       provenance or f"synthetic-row:{i}", **kwargs)


class RemediationTests(unittest.TestCase):
    def test_defect1_strict_boolean_attestation_and_states(self):
        for bad in ("false", "true", 0, 1, None, object()):
            with self.subTest(bad=repr(bad)), self.assertRaises(ValidationError):
                Scope("synthetic-r1", "scenario", "cohort-1", "file_order", None, bad)
        unknown = replace(S, source_states=None, complete_attestation=False)
        self.assertEqual(evaluate(unknown, [row()], C).status, "UNDEFINED_INCOMPLETE")
        self.assertEqual(evaluate(replace(unknown, complete_attestation=True), [row()], C).status, "PASS")
        for bad in (("A",), [SourceState("A", "complete")], (None,)):
            with self.assertRaises(ValidationError):
                replace(S, source_states=bad)
        with self.assertRaises(ValidationError):
            replace(S, complete_attestation=True)
        for status in ("missing", "incomplete"):
            result = evaluate(replace(S, source_states=(SourceState("A", "complete"), SourceState("B", status))), [row()], C)
            self.assertEqual((result.status, result.k, result.n), ("UNDEFINED_INCOMPLETE", None, None))
        self.assertEqual(evaluate(S, [], C).status, "UNDEFINED_EMPTY")
        self.assertEqual(evaluate(S, [row()], C).n, 1)  # complete B has zero requests

    def test_defect2_role_and_source_identity_are_independent(self):
        exploratory_scope = replace(S, role="exploratory")
        assigned = row(role="exploratory", original_source_id="000.csv", source_identity="synthetic_assignment")
        self.assertEqual(evaluate(exploratory_scope, [assigned], C).status, "PASS")
        real = replace(assigned, source_id="000.csv", source_identity="real_source")
        real_scope = replace(exploratory_scope, source_states=(SourceState("000.csv", "complete"),))
        self.assertEqual(evaluate(real_scope, [real], C).status, "PASS")
        with self.assertRaisesRegex(ValidationError, "role"):
            evaluate(S, [assigned], C)
        with self.assertRaisesRegex(ValidationError, "reserved"):
            evaluate(replace(S, role="reserved"), [row(role="reserved")], C)
        with self.assertRaises(ValidationError):
            replace(assigned, original_source_id=None)
        with self.assertRaises(ValidationError):
            replace(real, original_source_id="other")

    def test_defect3_source_order_canonical_fingerprint(self):
        swapped = replace(S, source_states=tuple(reversed(S.source_states)))
        observations = (row(),)
        first, second = evaluate(S, observations, C), evaluate(swapped, observations, C)
        self.assertEqual(first.to_json(), second.to_json())
        self.assertEqual(canonical_json(model_to_dict(S)), canonical_json(model_to_dict(swapped)))
        self.assertEqual(first.input_fingerprint, second.input_fingerprint)
        self.assertEqual(first.to_json(), evaluate(S, tuple(reversed(observations)), C).to_json())
        self.assertEqual(first, OracleResult.from_dict(json.loads(first.to_json())))
        for changed_scope, changed_rows, changed_contract in (
            (S, (replace(row(), latency_text="301"),), C),
            (S, (replace(row(), provenance="different-origin"),), C),
            (replace(S, source_states=(SourceState("A", "complete"), SourceState("B", "missing"))), observations, C),
            (S, observations, replace(C, threshold_text="301")),
        ):
            self.assertNotEqual(first.input_fingerprint, fingerprint(changed_scope, changed_rows, changed_contract))

    def test_defect4_result_semantic_mutations(self):
        good = evaluate(S, [row()], C)
        base = good.to_dict()
        mutations = [
            {"k": 999, "n": 1, "compliance": {"numerator": 999, "denominator": 1}},
            {"status": "BREACH"}, {"status": "UNKNOWN"}, {"reason_code": "UNKNOWN"},
            {"schema_version": "phase4a.v1"}, {"k": True}, {"n": -1}, {"k": -1},
            {"compliance": {"numerator": 2, "denominator": 1}},
            {"compliance": {"numerator": 1, "denominator": 0}},
            {"compliance": {"numerator": True, "denominator": 1}},
            {"compliance": {"numerator": 1, "denominator": -1}},
            {"target": {"numerator": 2, "denominator": 1}},
            {"target": {"numerator": 1, "denominator": 0}},
            {"target": {"numerator": True, "denominator": 1}},
            {"threshold_seconds": {"numerator": -1, "denominator": 1}},
            {"target": {"numerator": 1, "denominator": 1}, "status": "BREACH"},
            {"source_status": [{"source_id": "B", "status": "missing"}]},
            {"input_fingerprint": "0" * 63},
        ]
        for mutation in mutations:
            with self.subTest(mutation=mutation), self.assertRaises(ValidationError):
                OracleResult.from_dict({**copy.deepcopy(base), **mutation})
        for scope, rows in ((S, []), (replace(S, source_states=None), [row()]),
                            (replace(S, source_states=(SourceState("A", "missing"),)), [])):
            result = evaluate(scope, rows, C)
            self.assertEqual(result, OracleResult.from_dict(json.loads(result.to_json())))
        with self.assertRaises(ValidationError):
            OracleResult.from_dict({**base, "status": "UNDEFINED_EMPTY"})
        with self.assertRaises(ValidationError):
            OracleResult.from_dict({**base, "status": "UNDEFINED_INCOMPLETE"})
        good.verify_against(S, [row()], C)
        with self.assertRaisesRegex(ValidationError, "disagrees"):
            good.verify_against(S, [replace(row(), latency_text="500")], C)

    def test_defect5_mixed_roles_never_decide(self):
        with self.assertRaisesRegex(ValidationError, "role"):
            evaluate(S, [row(), row("2", role="reserved")], C)

    def test_defect6_batch_identity_and_membership(self):
        s2 = replace(S, scope_id="cohort-2")
        a = row("1", "200", provenance="raw:1")
        b = row("2", "200", scope_id="cohort-2", provenance="raw:2")
        self.assertEqual(len(evaluate_batch(((S, [a]), (s2, [b])), (C,))), 2)
        with self.assertRaisesRegex(ValidationError, "request ID repeated"):
            evaluate_batch(((S, [a]), (s2, [replace(a, scope_id="cohort-2", source_id="B")])), (C,))
        with self.assertRaisesRegex(ValidationError, "provenance repeated"):
            evaluate_batch(((S, [a]), (s2, [replace(b, provenance="raw:1")])), (C,))
        with self.assertRaisesRegex(ValidationError, "membership"):
            validate_batch(((S, [b]),))
        with self.assertRaisesRegex(ValidationError, "missing"):
            validate_batch(((S, None),))
        self.assertEqual(validate_batch(((replace(S, source_states=None), None),))[0][1], ())
        self.assertEqual(evaluate(S, [row("1", "200"), row("2", "200")], C).n, 2)
        other_scenario = replace(s2, scenario_id="other-scenario")
        other_row = replace(a, scenario_id="other-scenario", scope_id="cohort-2")
        self.assertEqual(len(validate_batch(((S, [a]), (other_scenario, [other_row])))), 2)

    def test_invalid_json_models_and_types(self):
        for cls, obj in ((Observation, row()), (Scope, S), (SLOContract, C), (SourceState, SourceState("A", "complete"))):
            raw = json.loads(json.dumps(asdict(obj)))
            self.assertEqual(from_dict(cls, raw), obj)
            with self.assertRaises(ValidationError):
                from_dict(cls, {**raw, "schema_version": "wrong"} if "schema_version" in raw else {**raw, "status": "wrong"})
            with self.assertRaises(ValidationError):
                from_dict(cls, [])
        raw_scope = json.loads(json.dumps(asdict(S)))
        for bad in ("false", 1, None):
            with self.assertRaises(ValidationError):
                from_dict(Scope, {**raw_scope, "complete_attestation": bad})
        with self.assertRaises(ValidationError):
            from_dict(Scope, {**raw_scope, "source_states": [None]})
        with self.assertRaises(ValidationError):
            evaluate("wrong", [row()], C)
        with self.assertRaises(ValidationError):
            evaluate(S, [row()], "wrong")

