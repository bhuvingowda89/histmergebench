"""Descriptive decision and coverage accounting; no inferential statistics."""

from collections import Counter, defaultdict

from .decisions import MethodResult
from .model import ValidationError


def _rate(numerator, denominator):
    return None if denominator == 0 else numerator / denominator


def summarize_method(results, planned=None, invalid_failed=0):
    items = tuple(results)
    if any(type(r) is not MethodResult for r in items):
        raise ValidationError("summary requires MethodResult objects")
    if type(invalid_failed) is not int or invalid_failed < 0:
        raise ValidationError("invalid failed-case count")
    if planned is None:
        planned = len(items) + invalid_failed
    if type(planned) is not int or planned != len(items) + invalid_failed:
        raise ValidationError("planned must equal matched plus invalid/failed cases")
    defined = [r for r in items if r.oracle.status in {"PASS", "BREACH"}]
    passes = [r for r in defined if r.oracle.status == "PASS"]
    breaches = [r for r in defined if r.oracle.status == "BREACH"]
    decided = [r for r in defined if r.point_decision in {"PASS", "BREACH"}]
    decided_pass = [r for r in passes if r.point_decision in {"PASS", "BREACH"}]
    decided_breach = [r for r in breaches if r.point_decision in {"PASS", "BREACH"}]
    false_breach = sum(r.point_decision == "BREACH" for r in passes)
    missed_breach = sum(r.point_decision == "PASS" for r in breaches)
    errors = false_breach + missed_breach
    numeric = [r for r in defined if r.point is not None]
    bounded = [r for r in defined if r.lower is not None and r.upper is not None]
    bound_decided = [r for r in defined if r.bound_decision in {"PASS", "BREACH"}]
    violations = sum(not r.lower <= r.oracle.compliance <= r.upper for r in bounded)
    reasons = dict(sorted(Counter(r.reason for r in items).items()))
    return {
        "method_id": items[0].method_id if items else None,
        "planned": planned, "invalid_failed": invalid_failed, "oracle_undefined": len(items) - len(defined),
        "M_defined_oracle": len(defined), "oracle_pass": len(passes), "oracle_breach": len(breaches),
        "point_decided": len(decided), "point_unavailable": sum(r.point_decision == "UNAVAILABLE" for r in defined),
        "bound_decided": len(bound_decided),
        "bound_indeterminate": sum(r.bound_decision == "INDETERMINATE" for r in defined),
        "bound_unavailable": sum(r.bound_decision == "UNAVAILABLE" for r in defined),
        "false_breach": false_breach, "missed_breach": missed_breach, "disagreement": errors,
        "false_breach_rate_all_oracle_pass": _rate(false_breach, len(passes)),
        "false_breach_rate_decided_oracle_pass": _rate(false_breach, len(decided_pass)),
        "missed_breach_rate_all_oracle_breach": _rate(missed_breach, len(breaches)),
        "missed_breach_rate_decided_oracle_breach": _rate(missed_breach, len(decided_breach)),
        "disagreement_rate_all_defined": _rate(errors, len(defined)),
        "disagreement_rate_decided": _rate(errors, len(decided)),
        "point_coverage": _rate(len(decided), len(defined)),
        "bound_decision_coverage": _rate(len(bound_decided), len(defined)),
        "numeric_estimates": len(numeric),
        "point_mae_percentage_points": _rate(sum(abs(r.point - float(r.oracle.compliance)) * 100 for r in numeric), len(numeric)),
        "point_signed_bias_percentage_points": _rate(sum((r.point - float(r.oracle.compliance)) * 100 for r in numeric), len(numeric)),
        "bounded_cases": len(bounded),
        "mean_bound_width_percentage_points": _rate(sum(float(r.upper - r.lower) * 100 for r in bounded), len(bounded)),
        "containment_violations": violations,
        "near_target_points": sum(r.near_target for r in defined),
        "reason_counts": reasons,
        "structural_occupied_bins_total": sum(r.occupied_bins for r in items),
        "structural_logical_boundaries_total": sum(r.logical_boundaries for r in items),
    }


def summarize(cases, invalid_failed=0):
    cases = tuple(cases)
    methods = sorted({m.method_id for c in cases for m in c["methods"]})
    grouped = defaultdict(list)
    for case in cases:
        for method in case["methods"]:
            grouped[(case["scenario_id"], case["contract_id"], method.method_id)].append(method)
    return {
        "version": "phase4bc.v1", "total_planned_per_method": len(cases) + invalid_failed,
        "invalid_failed_per_method": invalid_failed,
        "methods": {method: summarize_method((m for c in cases for m in c["methods"] if m.method_id == method),
                                             len(cases) + invalid_failed, invalid_failed) for method in methods},
        "scenario_contract_method": [
            {"scenario_id": scenario, "contract_id": contract,
             "method_id": method, "summary": summarize_method(grouped[(scenario, contract, method)])}
            for scenario, contract, method in sorted(grouped)
        ],
    }
