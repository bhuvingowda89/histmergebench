"""Preregistered scenario-cluster analysis for artificial/DEV outcomes only here."""

from fractions import Fraction
import math
import random
import statistics

from .model import ValidationError


def _fraction(value):
    if type(value) is not dict or set(value) != {"numerator", "denominator"}:
        raise ValidationError("invalid rational result")
    return Fraction(value["numerator"], value["denominator"])


def validate_case(case):
    if type(case) is not dict or not case.get("case_id") or case.get("status") not in {"COMPLETE", "UNAVAILABLE", "FAILED", "PARTIAL"}:
        raise ValidationError("invalid analysis case")
    if case["status"] != "COMPLETE":
        return
    oracle = case["oracle"]
    if oracle["status"] not in {"PASS", "BREACH", "UNDEFINED_EMPTY", "UNDEFINED_INCOMPLETE"}:
        raise ValidationError("invalid oracle status")
    methods = case["methods"]
    ids = [m["method_id"] for m in methods]
    if len(ids) != len(set(ids)):
        raise ValidationError("duplicate method result")
    if oracle["status"] in {"PASS", "BREACH"}:
        true = _fraction(oracle["compliance"])
        for method in methods:
            if method.get("lower") is not None or method.get("upper") is not None:
                if method.get("lower") is None or method.get("upper") is None:
                    raise ValidationError("incomplete bound interval")
                if not _fraction(method["lower"]) <= true <= _fraction(method["upper"]):
                    raise ValidationError("bound does not contain exact truth")


def paired_scenario_effect(cases, left="hetero_custom_local", right="hetero_custom_merge", expected_per_scenario=100,
                           expected_scenarios=None):
    """Risk difference local minus merge; negative favors local."""
    seen = set()
    grouped = {}
    for case in cases:
        validate_case(case)
        case_id = case["case_id"]
        if case_id in seen:
            raise ValidationError("duplicate analysis case ID")
        seen.add(case_id)
        scenario = case_id.split(":")[1]
        if scenario not in grouped:
            grouped[scenario] = []
        grouped[scenario].append(case)
    if expected_scenarios is not None:
        expected_scenarios = tuple(expected_scenarios)
        if len(expected_scenarios) != len(set(expected_scenarios)) or set(grouped) - set(expected_scenarios):
            raise ValidationError("analysis scenario universe mismatch")
        for scenario in expected_scenarios:
            grouped.setdefault(scenario, [])
    rows = []
    for scenario, items in sorted(grouped.items()):
        if len(items) > expected_per_scenario:
            raise ValidationError("too many cases in scenario")
        diff_sum = 0
        paired = 0
        left_wrong = right_wrong = 0
        statuses = {"unavailable": 0, "failed": 0, "undefined": 0, "abstained": 0}
        for case in items:
            if case["status"] != "COMPLETE":
                statuses["failed" if case["status"] == "FAILED" else "unavailable"] += 1
                continue
            oracle = case["oracle"]
            if oracle["status"] not in {"PASS", "BREACH"}:
                statuses["undefined"] += 1
                continue
            methods = {m["method_id"]: m for m in case["methods"]}
            if left not in methods or right not in methods:
                raise ValidationError("primary method absent")
            a = methods[left]["point_decision"]
            b = methods[right]["point_decision"]
            if a not in {"PASS", "BREACH"} or b not in {"PASS", "BREACH"}:
                statuses["abstained"] += 1
                continue
            aw = int(a != oracle["status"])
            bw = int(b != oracle["status"])
            left_wrong += aw
            right_wrong += bw
            diff_sum += aw - bw
            paired += 1
        missing = expected_per_scenario - paired
        rows.append({"scenario_id": scenario, "expected": expected_per_scenario, "provided": len(items),
                     "absent": expected_per_scenario - len(items),
                     "defined": len(items) - statuses["failed"] - statuses["unavailable"] - statuses["undefined"],
                     "both_decided": paired, "left_wrong": left_wrong, "right_wrong": right_wrong,
                     "effect": None if paired == 0 else diff_sum / paired,
                     "missing_sensitivity_lower": (diff_sum - missing) / expected_per_scenario,
                     "missing_sensitivity_upper": (diff_sum + missing) / expected_per_scenario,
                     **statuses})
    eligible = [r["effect"] for r in rows if r["effect"] is not None]
    return {"polarity": f"{left}_minus_{right}", "scenario_rows": rows,
            "expected_scenarios": len(rows), "both_decided_scenarios": len(eligible),
            "effect": None if not eligible else statistics.mean(eligible),
            "sensitivity_lower": None if not rows else statistics.mean(r["missing_sensitivity_lower"] for r in rows),
            "sensitivity_upper": None if not rows else statistics.mean(r["missing_sensitivity_upper"] for r in rows)}


def bootstrap_cluster(effects, draws=10000, seed=620001):
    values = tuple(effects)
    if not values or any(not math.isfinite(x) for x in values):
        raise ValidationError("finite scenario effects required")
    rng = random.Random(seed)
    n = len(values)
    boot = sorted(sum(values[rng.randrange(n)] for _ in range(n)) / n for _ in range(draws))
    lo = boot[int(.025 * draws)]
    hi = boot[min(draws - 1, math.ceil(.975 * draws) - 1)]
    return {"draws": draws, "seed": seed, "ci95": [lo, hi], "mean": statistics.mean(values),
            "cluster_count": n}


def paired_sign_flip(effects, draws=10000, seed=620002):
    values = tuple(effects)
    if not values:
        raise ValidationError("at least one paired scenario required")
    observed = abs(statistics.mean(values))
    rng = random.Random(seed)
    extreme = 0
    for _ in range(draws):
        randomized = abs(sum(v if rng.getrandbits(1) else -v for v in values) / len(values))
        extreme += randomized >= observed - 1e-15
    return {"two_sided_p": (extreme + 1) / (draws + 1), "draws": draws, "seed": seed,
            "assumption": "scenario effect signs exchangeable under sharp symmetric null"}


def holm_adjust(p_values):
    if any(not 0 <= p <= 1 for p in p_values):
        raise ValidationError("p values outside [0,1]")
    order = sorted(range(len(p_values)), key=lambda i: p_values[i])
    adjusted = [0.0] * len(p_values)
    running = 0.0
    for rank, index in enumerate(order):
        running = max(running, min(1.0, (len(order) - rank) * p_values[index]))
        adjusted[index] = running
    return adjusted


def secondary_endpoints(cases, expected_scenarios=None):
    """Predeclared descriptive endpoint denominators; inference family is separate."""
    grouped = {}
    seen = set()
    for case in cases:
        validate_case(case)
        if case["case_id"] in seen:
            raise ValidationError("duplicate secondary case")
        seen.add(case["case_id"])
        scenario = case["case_id"].split(":")[1]
        row = grouped.setdefault(scenario, {"true_pass": 0, "true_breach": 0,
                                            "paired_pass": 0, "paired_breach": 0,
                                            "false_breach_local": 0, "false_breach_merge": 0,
                                            "missed_breach_local": 0, "missed_breach_merge": 0,
                                            "mae_pairs": 0, "mae_local_sum": 0.0, "mae_merge_sum": 0.0,
                                            "mixed_exp_decided_pairs": 0, "mixed_exp_local_wrong": 0,
                                            "mixed_exp_merge_wrong": 0, "abstained": 0, "undefined": 0,
                                            "present": 0, "failed": 0, "unavailable": 0})
        row["present"] += 1
        if case["status"] == "FAILED":
            row["failed"] += 1
        elif case["status"] == "UNAVAILABLE":
            row["unavailable"] += 1
        if case["status"] != "COMPLETE" or case["oracle"]["status"] not in {"PASS", "BREACH"}:
            row["undefined"] += 1
            continue
        oracle = case["oracle"]
        truth = oracle["status"]
        row["true_pass" if truth == "PASS" else "true_breach"] += 1
        methods = {m["method_id"]: m for m in case["methods"]}
        local = methods.get("hetero_custom_local")
        merge = methods.get("hetero_custom_merge")
        if local is None or merge is None:
            raise ValidationError("primary methods missing from secondary table")
        if local["point_decision"] not in {"PASS", "BREACH"} or merge["point_decision"] not in {"PASS", "BREACH"}:
            row["abstained"] += 1
        elif truth == "PASS":
            row["paired_pass"] += 1
            row["false_breach_local"] += local["point_decision"] == "BREACH"
            row["false_breach_merge"] += merge["point_decision"] == "BREACH"
        else:
            row["paired_breach"] += 1
            row["missed_breach_local"] += local["point_decision"] == "PASS"
            row["missed_breach_merge"] += merge["point_decision"] == "PASS"
        if local.get("point") is not None and merge.get("point") is not None:
            exact = float(_fraction(oracle["compliance"]))
            row["mae_pairs"] += 1
            row["mae_local_sum"] += abs(local["point"] - exact)
            row["mae_merge_sum"] += abs(merge["point"] - exact)
        exp_local = methods.get("mixed_exp_3_1_local")
        exp_merge = methods.get("mixed_exp_3_1_merge")
        if exp_local and exp_merge and exp_local["point_decision"] in {"PASS", "BREACH"} and exp_merge["point_decision"] in {"PASS", "BREACH"}:
            row["mixed_exp_decided_pairs"] += 1
            row["mixed_exp_local_wrong"] += exp_local["point_decision"] != truth
            row["mixed_exp_merge_wrong"] += exp_merge["point_decision"] != truth
    if expected_scenarios is not None:
        expected_scenarios = tuple(expected_scenarios)
        if len(set(expected_scenarios)) != len(expected_scenarios) or set(grouped) - set(expected_scenarios):
            raise ValidationError("secondary scenario universe mismatch")
        for scenario in expected_scenarios:
            grouped.setdefault(scenario, {"present": 0, "failed": 0, "unavailable": 0,
                                          "true_pass": 0, "true_breach": 0, "paired_pass": 0,
                                          "paired_breach": 0, "false_breach_local": 0,
                                          "false_breach_merge": 0, "missed_breach_local": 0,
                                          "missed_breach_merge": 0, "mae_pairs": 0,
                                          "mae_local_sum": 0.0, "mae_merge_sum": 0.0,
                                          "mixed_exp_decided_pairs": 0, "mixed_exp_local_wrong": 0,
                                          "mixed_exp_merge_wrong": 0, "abstained": 0, "undefined": 0})
    output = []
    for scenario, row in sorted(grouped.items()):
        def rate(numerator, denominator):
            return None if row[denominator] == 0 else row[numerator] / row[denominator]
        output.append({"scenario_id": scenario, "expected": 100 if expected_scenarios is not None else None,
                       "absent": 100 - row["present"] if expected_scenarios is not None else None, **row,
                       "false_breach_local_rate": rate("false_breach_local", "paired_pass"),
                       "false_breach_merge_rate": rate("false_breach_merge", "paired_pass"),
                       "missed_breach_local_rate": rate("missed_breach_local", "paired_breach"),
                       "missed_breach_merge_rate": rate("missed_breach_merge", "paired_breach"),
                       "mae_local": rate("mae_local_sum", "mae_pairs"),
                       "mae_merge": rate("mae_merge_sum", "mae_pairs")})
    return {"scenario_rows": output, "formal_family": ["false_breach_local_minus_merge",
            "missed_breach_local_minus_merge", "mae_local_minus_merge",
            "mixed_exp_disagreement_local_minus_merge"],
            "multiplicity": "Holm for formal secondary p values; zero class denominators are null"}


def power_sensitivity(seed=620003, draws=2000):
    """Assumption-only scenario-level simulation; no held-out observations."""
    rng = random.Random(seed)
    rows = []
    for n in (50, 100, 268):
        for sd in (.1, .25):
            for true_effect in (.02, .05, .1):
                detections = 0
                for _ in range(draws):
                    effects = [max(-1, min(1, rng.gauss(true_effect, sd))) for _ in range(n)]
                    mean = statistics.mean(effects)
                    estimated_sd = statistics.stdev(effects) if n > 1 else sd
                    detections += abs(mean) > 1.96 * estimated_sd / math.sqrt(n)
                fraction = detections / draws
                rows.append({"scenario_clusters": n, "between_scenario_sd": sd,
                             "assumed_effect": true_effect, "simulated_detection_fraction": fraction,
                             "simulation_monte_carlo_se": math.sqrt(fraction * (1 - fraction) / draws),
                             "normal_approx_80pct_detectable_abs_effect": 2.8 * sd / math.sqrt(n)})
    return {"seed": seed, "draws_per_condition": draws, "rows": rows,
            "note": "Assumption-only sensitivity; not a campaign acceptance criterion or observed power."}
