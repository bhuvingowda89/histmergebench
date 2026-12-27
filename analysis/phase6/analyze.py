"""Read-only Phase 6 analysis of committed HistMergeBench Phase 5 aggregate results.

Usage: PYTHONPATH=src:. python3.11 analysis/phase6/analyze.py --run-root
  artifacts/phase5_runs/phase5-final-v1 --out artifacts/phase6
Only standard-library modules are required. No raw source or generator is used.
"""

import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
from fractions import Fraction
import hashlib
import io
import json
import math
import os
from pathlib import Path
import random
import re
import shutil
import statistics
import subprocess
import sys
import zipfile

from histmergebench.campaign import TT_IDS, FINAL_METHOD_IDS, canonical, contracts, load_config, sha, validate_unit
from histmergebench.model import ValidationError
from histmergebench.resource_fh import block_pair
from scripts.phase4fh import ART, CONFIG, ROOT, validate
from scripts.run_phase5_domains import DOMAINS, expected_domains

FREEZE = "8678ce75832efa46b4a8eb706b3bfa9499bf148c335ed1f57e681e34b614a134"
RUN_ID = "phase5-final-v1"
REVIEW_SHA = "6e9e0f8507d4ae3a2162ab18d89655bf94ac7dca8756f6bf56c2711bef9edd6b"
PAIRS = {
    "hetero_custom": ("hetero_custom_local", "hetero_custom_merge"),
    "uniform_custom": ("uniform_custom_local", "uniform_custom_merge"),
    **{f"uniform_exp_s{i}": (f"uniform_exp_s{i}_local", f"uniform_exp_s{i}_merge") for i in range(1, 5)},
    "mixed_exp_3_1": ("mixed_exp_3_1_local", "mixed_exp_3_1_merge"),
    "mixed_custom_exp": ("mixed_custom_exp_local", "mixed_custom_exp_merge"),
}
METHOD_FIELDS = ("domain", "case_id", "unit_id", "file_id", "cohort_index", "source_count",
                 "allocation", "regime", "seed", "contract_id", "threshold_ms", "target",
                 "oracle_k", "oracle_n", "oracle_decision", "method_id", "point", "point_decision",
                 "bound_lower_num", "bound_lower_den", "bound_upper_num", "bound_upper_den",
                 "bound_decision", "reason", "case_status")


def fail(message):
    raise ValidationError(message)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def ratio(value):
    if not isinstance(value, dict) or set(value) != {"numerator", "denominator"}:
        fail("invalid rational field")
    a, b = value["numerator"], value["denominator"]
    if type(a) is not int or type(b) is not int or b <= 0:
        fail("invalid rational numerator/denominator")
    return Fraction(a, b)


def quantile(values, q):
    if not values:
        return None
    data = sorted(values)
    x = (len(data) - 1) * q
    lo = math.floor(x)
    hi = math.ceil(x)
    return data[lo] * (hi - x) + data[hi] * (x - lo) if lo != hi else data[lo]


def div(a, b):
    return a / b if b else None


def joint_outcome(oracle, local, merge):
    if oracle not in {"PASS", "BREACH"} or local not in {"PASS", "BREACH"} or merge not in {"PASS", "BREACH"}:
        return None
    a, b = local != oracle, merge != oracle
    return "both_correct" if not a and not b else "local_only_correct" if not a else "merge_only_correct" if not b else "both_wrong"


def paired_file_effect(local_wrong, merge_wrong, paired, expected=100):
    if expected <= 0 or not 0 <= local_wrong <= paired or not 0 <= merge_wrong <= paired or not 0 <= paired <= expected:
        fail("invalid paired file counts")
    diff = local_wrong - merge_wrong
    return {"conditional_effect": div(diff, paired),
            "sensitivity_lower": (diff - (expected - paired)) / expected,
            "sensitivity_upper": (diff + (expected - paired)) / expected}


def temporal_pair_cause(local_status, oracle_status, merge):
    if local_status != "VALUE":
        return "LOCAL_" + local_status
    if oracle_status not in {"PASS", "BREACH"}:
        return "ORACLE_UNDEFINED"
    if merge.get("status") == "INCOMPATIBLE_MIXED_CLASSIC_NATIVE":
        return "INCOMPATIBLE_MIXED_CLASSIC_NATIVE"
    engine_status = merge.get("engine", {}).get("status")
    return "ELIGIBLE" if engine_status == "VALUE" else "MERGE_" + str(engine_status or merge.get("status", "UNKNOWN"))


def json_out(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n")


def csv_out(path, rows, fields=None):
    rows = list(rows)
    if fields is None:
        fields = list(rows[0]) if rows else []
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


class ZipCSV:
    """One deterministic ZIP-deflated aggregate CSV per domain."""
    def __init__(self, path, fields):
        self.path, self.fields = path, fields

    def __enter__(self):
        self.archive = zipfile.ZipFile(self.path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9)
        info = zipfile.ZipInfo(self.path.stem + ".csv", date_time=(2026, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        self.text = io.TextIOWrapper(self.archive.open(info, "w"), encoding="utf-8", newline="")
        self.writer = csv.DictWriter(self.text, fieldnames=self.fields)
        self.writer.writeheader()
        self.count = 0
        return self

    def write(self, row):
        self.writer.writerow({key: row.get(key, "") for key in self.fields})
        self.count += 1

    def __exit__(self, *_):
        self.text.close()
        self.archive.close()


class Metrics:
    def __init__(self):
        self.c = Counter()
        self.widths = []
        self.mae = 0.0
        self.bias = 0.0

    def add(self, truth, oracle, method, target):
        c = self.c
        c["planned"] += 1
        if oracle not in {"PASS", "BREACH"}:
            c["oracle_undefined"] += 1
            return
        c["oracle_defined"] += 1
        c["oracle_" + oracle.lower()] += 1
        decision = method["point_decision"]
        c["point_" + decision.lower()] += 1
        point = method["point"]
        if point is not None:
            c["point_numeric"] += 1
            self.mae += abs(point - float(truth))
            self.bias += point - float(truth)
        if decision in {"PASS", "BREACH"}:
            c["point_decided"] += 1
            c["decided_true_" + oracle.lower()] += 1
            if decision != oracle:
                c["wrong"] += 1
                c["false_breach" if oracle == "PASS" else "missed_breach"] += 1
        bound = method["bound_decision"]
        c["bound_" + bound.lower()] += 1
        if method["lower"] is not None:
            lower, upper = ratio(method["lower"]), ratio(method["upper"])
            self.widths.append(float(upper - lower))
            c["bounded"] += 1
            if not lower <= truth <= upper:
                c["bound_violations"] += 1
        if bound in {"PASS", "BREACH"}:
            c["bound_decided"] += 1
            c["bound_wrong" if bound != oracle else "bound_correct"] += 1

    def row(self):
        c = self.c
        keys = ("planned", "oracle_defined", "oracle_pass", "oracle_breach", "oracle_undefined",
                "point_decided", "point_pass", "point_breach", "point_unavailable", "point_indeterminate",
                "point_no_result", "point_numeric", "wrong", "false_breach", "missed_breach",
                "decided_true_pass", "decided_true_breach", "bounded", "bound_pass", "bound_breach",
                "bound_indeterminate", "bound_unavailable", "bound_decided", "bound_correct",
                "bound_wrong", "bound_violations")
        output = {key: c[key] for key in keys}
        output.update({"point_coverage_defined": div(c["point_decided"], c["oracle_defined"]),
                       "point_coverage_true_pass": div(c["decided_true_pass"], c["oracle_pass"]),
                       "point_coverage_true_breach": div(c["decided_true_breach"], c["oracle_breach"]),
                       "conditional_error": div(c["wrong"], c["point_decided"]),
                       "wrong_per_planned": div(c["wrong"], c["planned"]),
                       "wrong_per_defined": div(c["wrong"], c["oracle_defined"]),
                       "false_breach_rate_decided_pass": div(c["false_breach"], c["decided_true_pass"]),
                       "missed_breach_rate_decided_breach": div(c["missed_breach"], c["decided_true_breach"]),
                       "mae_numeric": div(self.mae, c["point_numeric"]),
                       "signed_bias_numeric": div(self.bias, c["point_numeric"]),
                       "bound_decision_coverage": div(c["bound_decided"], c["oracle_defined"]),
                       "bound_mean_width": div(sum(self.widths), len(self.widths)),
                       "bound_median_width": quantile(self.widths, .5),
                       "bound_q25_width": quantile(self.widths, .25),
                       "bound_q75_width": quantile(self.widths, .75)})
        return output


def audit_index(run, out):
    index_path = ROOT / "artifacts/phase5_results/FILE_INDEX.json"
    index = json.loads(index_path.read_bytes())
    if index["run_id"] != RUN_ID or index["freeze_sha256"] != FREEZE or len(index["files"]) != 3343:
        fail("Phase 5 file index identity/count mismatch")
    listed = set()
    bytes_total = 0
    for item in index["files"]:
        name = item["path"]
        if name in listed:
            fail("duplicate indexed result path")
        listed.add(name)
        path = ROOT / name
        if not path.is_relative_to(run) or path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(run.resolve()):
            fail("unsafe/missing indexed result path: " + name)
        if path.stat().st_size != item["bytes"] or digest(path) != item["sha256"]:
            fail("indexed result bytes differ: " + name)
        bytes_total += item["bytes"]
    actual = {str(path.relative_to(ROOT)) for path in run.rglob("*") if path.is_file() or path.is_symlink()}
    if actual != listed:
        fail("indexed result path universe differs from disk")
    return {"index_sha256": digest(index_path), "file_count": len(listed), "bytes": bytes_total,
            "file_index": index_path, "index": index}


def validate_case_record(case, unit, domain, config):
    oracle = case["oracle"]
    if case["status"] != "COMPLETE" or oracle["scope_id"] != unit or oracle["contract_id"] != case["case_id"].removeprefix(unit + ":"):
        fail("case/oracle identity mismatch")
    match = re.fullmatch(r"(?:local_)?t(\d+)ms_q(0\.\d+)", oracle["contract_id"])
    if not match:
        fail("unexpected contract ID")
    threshold, target_text = int(match.group(1)), match.group(2)
    allowed = config["secondary" if domain == "secondary" else "primary"]
    if threshold not in allowed["threshold_ms"] or target_text not in allowed["targets"]:
        fail("contract outside frozen grid")
    target = Fraction(target_text)
    if ratio(oracle["threshold_seconds"]) != Fraction(threshold, 1000) or ratio(oracle["target"]) != target:
        fail("oracle threshold/target mismatch")
    k, n = oracle["k"], oracle["n"]
    if type(k) is not int or type(n) is not int or not 0 <= k <= n or n <= 0:
        fail("oracle count invalid")
    truth = Fraction(k, n)
    if ratio(oracle["compliance"]) != truth or oracle["status"] != ("PASS" if truth >= target else "BREACH"):
        fail("oracle rational truth/decision mismatch")
    if domain == "primary" and n != 200 or domain in {"synthetic", "secondary"} and n != 400:
        fail("oracle cohort/request count mismatch")
    methods = case["methods"]
    if tuple(method["method_id"] for method in methods) != FINAL_METHOD_IDS:
        fail("method coverage/order mismatch")
    for method in methods:
        if method["oracle"] != oracle or method["contract_id"] != oracle["contract_id"] or method["scope_id"] != unit:
            fail("nested method oracle/identity differs")
        lo, hi, point = method["lower"], method["upper"], method["point"]
        if lo is None or hi is None:
            if lo is not None or hi is not None or method["bound_decision"] != "UNAVAILABLE":
                fail("incomplete/unavailable bound mismatch")
        else:
            lower, upper = ratio(lo), ratio(hi)
            if not 0 <= lower <= upper <= 1 or not lower <= truth <= upper:
                fail("bound containment/range failure")
            decision = "PASS" if lower >= target else "BREACH" if upper < target else "INDETERMINATE"
            if method["bound_decision"] != decision:
                fail("bound decision mismatch")
        if point is None:
            if method["point_decision"] != "UNAVAILABLE" or method["reason"] not in {
                    "MIXED_FAMILY_MERGE_UNAVAILABLE", "COUNTER_THRESHOLD_UNSUPPORTED"}:
                fail("point unavailable reason/status mismatch")
        elif type(point) not in {int, float} or not math.isfinite(point) or not 0 <= point <= 1 or method["point_decision"] != (
                "PASS" if point >= float(target) else "BREACH"):
            fail("numeric point/decision mismatch")
    return threshold, target_text, truth


def method_row(domain, unit, case, method, threshold, target_text, factors):
    oracle = case["oracle"]
    lo, hi = method["lower"], method["upper"]
    return {"domain": domain, "case_id": case["case_id"], "unit_id": unit,
            "file_id": factors.get("file_id", ""), "cohort_index": factors.get("cohort_index", ""),
            "source_count": factors.get("source_count", ""), "allocation": factors.get("allocation", ""),
            "regime": factors.get("regime", ""), "seed": factors.get("seed", ""),
            "contract_id": oracle["contract_id"], "threshold_ms": threshold,
            "target": target_text, "oracle_k": oracle["k"], "oracle_n": oracle["n"],
            "oracle_decision": oracle["status"], "method_id": method["method_id"],
            "point": "" if method["point"] is None else repr(method["point"]),
            "point_decision": method["point_decision"],
            "bound_lower_num": "" if lo is None else lo["numerator"],
            "bound_lower_den": "" if lo is None else lo["denominator"],
            "bound_upper_num": "" if hi is None else hi["numerator"],
            "bound_upper_den": "" if hi is None else hi["denominator"],
            "bound_decision": method["bound_decision"], "reason": method["reason"],
            "case_status": case["status"]}


def metrics_table(mapping, labels):
    return [{**dict(zip(labels, key)), **metric.row()} for key, metric in
            sorted(mapping.items(), key=lambda item: tuple(map(str, item[0])))]


def primary_analysis(files, out, config):
    stats = defaultdict(Metrics)
    per_file = defaultdict(lambda: {"paired": 0, "local_wrong": 0, "merge_wrong": 0,
                                    "pass": 0, "breach": 0, "fp_local": 0, "fp_merge": 0,
                                    "fn_local": 0, "fn_merge": 0, "mae_local_sum": 0.0,
                                    "mae_merge_sum": 0.0, "mae_pairs": 0,
                                    "mixed_local_wrong": 0, "mixed_merge_wrong": 0,
                                    "mixed_pairs": 0})
    joint = Counter()
    strata = defaultdict(lambda: defaultdict(list))
    missed = []
    cases_seen = set()
    count = 0
    with ZipCSV(out / "PRIMARY_CASE_METHODS.zip", METHOD_FIELDS) as ledger:
        for path in files:
            record = json.loads(path.read_bytes())
            unit = record["unit_id"]
            file_id, cohort = unit.split(":")[1:]
            factors = {"file_id": file_id, "cohort_index": int(cohort[1:])}
            for case in record["payload"]["cases"]:
                if case["case_id"] in cases_seen:
                    fail("duplicate primary case")
                cases_seen.add(case["case_id"])
                threshold, target_text, truth = validate_case_record(case, unit, "primary", config)
                oracle = case["oracle"]["status"]
                methods = {m["method_id"]: m for m in case["methods"]}
                for method in case["methods"]:
                    ledger.write(method_row("primary", unit, case, method, threshold, target_text, factors))
                    for key in ((method["method_id"], "ALL", "ALL"),
                                (method["method_id"], threshold, target_text)):
                        stats[key].add(truth, oracle, method, Fraction(target_text))
                local, merge = methods["hetero_custom_local"], methods["hetero_custom_merge"]
                a, b = local["point_decision"], merge["point_decision"]
                if a in {"PASS", "BREACH"} and b in {"PASS", "BREACH"}:
                    f = per_file[file_id]
                    f["paired"] += 1
                    aw, bw = int(a != oracle), int(b != oracle)
                    f["local_wrong"] += aw
                    f["merge_wrong"] += bw
                    f["pass" if oracle == "PASS" else "breach"] += 1
                    if oracle == "PASS":
                        f["fp_local"] += aw
                        f["fp_merge"] += bw
                    else:
                        f["fn_local"] += aw
                        f["fn_merge"] += bw
                    joint[(oracle, joint_outcome(oracle, a, b))] += 1
                    strata[(threshold, target_text)][file_id].append(aw - bw)
                    if oracle == "BREACH" and aw:
                        missed.append({"case_id": case["case_id"], "file_id": file_id,
                                       "oracle_k": case["oracle"]["k"], "oracle_n": case["oracle"]["n"],
                                       "truth": float(truth), "target": target_text,
                                       "local_point": local["point"], "local_lower": local["lower"],
                                       "local_upper": local["upper"], "local_bound_decision": local["bound_decision"],
                                       "merge_point": merge["point"], "merge_lower": merge["lower"],
                                       "merge_upper": merge["upper"], "merge_bound_decision": merge["bound_decision"]})
                    if local["point"] is not None and merge["point"] is not None:
                        f["mae_pairs"] += 1
                        f["mae_local_sum"] += abs(local["point"] - float(truth))
                        f["mae_merge_sum"] += abs(merge["point"] - float(truth))
                xl, xm = methods["mixed_exp_3_1_local"], methods["mixed_exp_3_1_merge"]
                if xl["point_decision"] in {"PASS", "BREACH"} and xm["point_decision"] in {"PASS", "BREACH"}:
                    f = per_file[file_id]
                    f["mixed_pairs"] += 1
                    f["mixed_local_wrong"] += xl["point_decision"] != oracle
                    f["mixed_merge_wrong"] += xm["point_decision"] != oracle
                count += 1
        if ledger.count != 482400 or count != 26800 or len(cases_seen) != 26800:
            fail("primary row/case count mismatch")
    file_rows = []
    for file_id in TT_IDS:
        f = per_file[file_id]
        if f["paired"] != 100:
            fail("primary file lacks 100 paired decisions")
        file_rows.append({"file_id": file_id, **f,
                          "effect_local_minus_merge": paired_file_effect(f["local_wrong"], f["merge_wrong"], f["paired"])["conditional_effect"],
                          "false_breach_local_rate": div(f["fp_local"], f["pass"]),
                          "false_breach_merge_rate": div(f["fp_merge"], f["pass"]),
                          "missed_breach_local_rate": div(f["fn_local"], f["breach"]),
                          "missed_breach_merge_rate": div(f["fn_merge"], f["breach"]),
                          "mae_local": div(f["mae_local_sum"], f["mae_pairs"]),
                          "mae_merge": div(f["mae_merge_sum"], f["mae_pairs"])})
    csv_out(out / "PRIMARY_FILE_EFFECTS.csv", file_rows)
    csv_out(out / "PRIMARY_METHOD_MATRIX.csv", metrics_table(stats, ("method_id", "threshold_ms", "target")))
    csv_out(out / "PRIMARY_JOINT.csv", [
        {"oracle_class": klass, "joint_outcome": label, "count": joint[(klass, label)]}
        for klass in ("PASS", "BREACH") for label in
        ("both_correct", "local_only_correct", "merge_only_correct", "both_wrong")])
    strata_rows = []
    for (threshold, target_text), grouped in sorted(strata.items()):
        effects = [sum(grouped[file_id]) / len(grouped[file_id]) for file_id in TT_IDS]
        strata_rows.append({"threshold_ms": threshold, "target": target_text,
                            "file_clusters": len(effects), "paired_cases": sum(map(len, grouped.values())),
                            "file_macro_effect_local_minus_merge": statistics.mean(effects),
                            "file_median_effect": statistics.median(effects),
                            "file_effect_q25": quantile(effects, .25), "file_effect_q75": quantile(effects, .75)})
    csv_out(out / "PRIMARY_STRATA.csv", strata_rows)
    effects = [row["effect_local_minus_merge"] for row in file_rows]
    estimate = statistics.mean(effects)
    rng = random.Random(620001)
    boot = sorted(sum(effects[rng.randrange(268)] for _ in range(268)) / 268 for _ in range(10000))
    ci = [boot[250], boot[9749]]
    rng = random.Random(620002)
    observed = abs(estimate)
    extreme = sum(abs(sum(v if rng.getrandbits(1) else -v for v in effects) / 268) >= observed - 1e-15
                  for _ in range(10000))
    p_value = (extreme + 1) / 10001
    original = json.loads((ROOT / "artifacts/phase5_runs/phase5-final-v1/PRIMARY_ANALYSIS.json").read_bytes())
    if (abs(estimate - original["primary"]["effect"]) > 1e-12 or
            any(abs(a-b) > 1e-12 for a, b in zip(ci, original["primary_bootstrap_10000"]["ci95"])) or
            abs(p_value - original["primary_sign_flip_10000"]["two_sided_p"]) > 1e-12):
        fail("independent primary calculation differs from frozen analysis")
    if len(missed) != 2:
        fail("local missed-breach case count differs")
    json_out(out / "PRIMARY_MISSED_BREACH_CASES.json", missed)
    totals = Counter()
    for f in per_file.values():
        for key in ("local_wrong", "merge_wrong", "pass", "breach", "fp_local", "fp_merge",
                    "fn_local", "fn_merge", "mixed_local_wrong", "mixed_merge_wrong", "mixed_pairs"):
            totals[key] += f[key]
    contrasts = []
    contrast_specs = (
        ("false_breach_rate_local_minus_merge", "fp_local", "fp_merge", "pass"),
        ("missed_breach_rate_local_minus_merge", "fn_local", "fn_merge", "breach"),
        ("mixed_exp_disagreement_local_minus_merge", "mixed_local_wrong", "mixed_merge_wrong", "mixed_pairs"),
    )
    for label, left, right, denominator in contrast_specs:
        eligible_files = [f for f in per_file.values() if f[denominator]]
        eligible = [(f[left] - f[right]) / f[denominator] for f in eligible_files]
        contrasts.append({"contrast": label, "eligible_file_clusters": len(eligible),
                          "macro_file_effect": statistics.mean(eligible) if eligible else None,
                          "macro_local": statistics.mean(f[left]/f[denominator] for f in eligible_files) if eligible_files else None,
                          "macro_merge": statistics.mean(f[right]/f[denominator] for f in eligible_files) if eligible_files else None,
                          "pooled_descriptive_effect": div(totals[left] - totals[right], totals[denominator]),
                          "pooled_local": div(totals[left],totals[denominator]),
                          "pooled_merge": div(totals[right],totals[denominator]),
                          "pooled_denominator": totals[denominator], "formal_p_value": None})
    mae_file = [(f["mae_local_sum"] - f["mae_merge_sum"]) / f["mae_pairs"]
                for f in per_file.values() if f["mae_pairs"]]
    contrasts.append({"contrast": "mae_local_minus_merge", "eligible_file_clusters": len(mae_file),
                      "macro_file_effect": statistics.mean(mae_file) if mae_file else None,
                      "macro_local": statistics.mean(f["mae_local_sum"]/f["mae_pairs"] for f in per_file.values() if f["mae_pairs"]),
                      "macro_merge": statistics.mean(f["mae_merge_sum"]/f["mae_pairs"] for f in per_file.values() if f["mae_pairs"]),
                      "pooled_descriptive_effect": div(sum(f["mae_local_sum"] - f["mae_merge_sum"]
                                                       for f in per_file.values()),
                                                       sum(f["mae_pairs"] for f in per_file.values())),
                      "pooled_local": div(sum(f["mae_local_sum"] for f in per_file.values()),sum(f["mae_pairs"] for f in per_file.values())),
                      "pooled_merge": div(sum(f["mae_merge_sum"] for f in per_file.values()),sum(f["mae_pairs"] for f in per_file.values())),
                      "pooled_denominator": sum(f["mae_pairs"] for f in per_file.values()), "formal_p_value": None})
    csv_out(out / "PRIMARY_SECONDARY_CONTRASTS.csv", contrasts)
    result = {"schema": "phase6.primary.v1", "file_clusters": 268, "paired_cases": 26800,
              "effect_local_minus_merge": estimate, "bootstrap_ci95": ci, "bootstrap_draws": 10000,
              "bootstrap_seed": 620001, "sign_flip_two_sided_p": p_value,
              "sign_flip_extreme_draws": extreme, "sign_flip_draws": 10000,
              "sign_flip_seed": 620002, "monte_carlo_p_floor": 1 / 10001,
              "sign_flip_assumption": "exchangeable file-effect signs under sharp symmetric null",
              "practical_threshold_abs_risk_difference": .05,
              "file_effect_min": min(effects), "file_effect_q25": quantile(effects, .25),
              "file_effect_median": quantile(effects, .5), "file_effect_q75": quantile(effects, .75),
              "file_effect_max": max(effects), "file_sign_counts": dict(Counter(
                  "negative" if x < 0 else "positive" if x > 0 else "tie" for x in effects)),
              "sensitivity_lower": estimate, "sensitivity_upper": estimate,
              "counts": dict(totals), "joint": {f"{klass}:{outcome}": joint[(klass, outcome)]
                                        for klass in ("PASS", "BREACH") for outcome in
                                        ("both_correct", "local_only_correct", "merge_only_correct", "both_wrong")},
              "relative_wrong_decision_reduction": div(totals["merge_wrong"] - totals["local_wrong"], totals["merge_wrong"]),
              "secondary_contrasts": contrasts, "no_secondary_p_values": True}
    json_out(out / "PRIMARY_REANALYSIS.json", result)
    return result, stats


def synthetic_analysis(files, out, config):
    stats = defaultdict(Metrics)
    seed_rows = []
    cells = defaultdict(set)
    case_ids = set()
    with ZipCSV(out / "SYNTHETIC_CASE_METHODS.zip", METHOD_FIELDS) as ledger:
        for path in files:
            record = json.loads(path.read_bytes())
            unit = record["unit_id"]
            match = re.fullmatch(r"syn:(\d+):(balanced|80:20|95:5):([^:]+):(\d+)", unit)
            if not match:
                fail("synthetic unit ID malformed")
            sources, allocation, regime, seed = int(match[1]), match[2], match[3], int(match[4])
            if (sources not in config["synthetic"]["source_counts"] or
                    allocation not in config["synthetic"]["allocations"] or
                    regime not in config["synthetic"]["regimes"] or
                    seed not in config["synthetic"]["final_seeds"] or
                    record["payload"]["observations"] != 400):
                fail("synthetic factor or observation count mismatch")
            cell = (sources, allocation, regime)
            cells[cell].add(seed)
            factors = {"source_count": sources, "allocation": allocation, "regime": regime, "seed": seed}
            pair_counts = {name: Counter() for name in PAIRS}
            for case in record["payload"]["cases"]:
                if case["case_id"] in case_ids:
                    fail("duplicate synthetic case")
                case_ids.add(case["case_id"])
                threshold, target_text, truth = validate_case_record(case, unit, "synthetic", config)
                oracle = case["oracle"]["status"]
                methods = {m["method_id"]: m for m in case["methods"]}
                for method in case["methods"]:
                    ledger.write(method_row("synthetic", unit, case, method, threshold, target_text, factors))
                    for key in ((*cell, method["method_id"], "ALL", "ALL"),
                                (*cell, method["method_id"], threshold, target_text)):
                        stats[key].add(truth, oracle, method, Fraction(target_text))
                for name, (local_id, merge_id) in PAIRS.items():
                    local, merge = methods[local_id], methods[merge_id]
                    counter = pair_counts[name]
                    counter["planned"] += 1
                    if local["point_decision"] in {"PASS", "BREACH"} and merge["point_decision"] in {"PASS", "BREACH"}:
                        counter["paired"] += 1
                        counter["local_wrong"] += local["point_decision"] != oracle
                        counter["merge_wrong"] += merge["point_decision"] != oracle
                    if local["point"] is not None and merge["point"] is not None:
                        counter["mae_pairs"] += 1
                        counter["mae_diff_sum"] += abs(local["point"] - float(truth)) - abs(merge["point"] - float(truth))
            for name, counter in pair_counts.items():
                seed_rows.append({**factors, "unit_id": unit, "pair": name,
                                  "planned_contracts": counter["planned"], "paired_contracts": counter["paired"],
                                  "local_wrong": counter["local_wrong"], "merge_wrong": counter["merge_wrong"],
                                  "effect_local_minus_merge": div(counter["local_wrong"] - counter["merge_wrong"], counter["paired"]),
                                  "mae_pairs": counter["mae_pairs"],
                                  "mae_effect_local_minus_merge": div(counter["mae_diff_sum"],counter["mae_pairs"])})
        if ledger.count != 64800 or len(case_ids) != 3600:
            fail("synthetic row/case count mismatch")
    if len(cells) != 36 or any(seeds != set(config["synthetic"]["final_seeds"]) for seeds in cells.values()):
        fail("synthetic 36-cell seed coverage mismatch")
    csv_out(out / "SYNTHETIC_METHOD_MATRIX.csv", metrics_table(stats,
            ("source_count", "allocation", "regime", "method_id", "threshold_ms", "target")))
    csv_out(out / "SYNTHETIC_SEED_EFFECTS.csv", seed_rows)
    by_cell = defaultdict(list)
    by_factor = defaultdict(list)
    mae_by_cell = defaultdict(list)
    mae_by_factor = defaultdict(list)
    for row in seed_rows:
        if row["effect_local_minus_merge"] is None:
            continue
        by_cell[(row["source_count"], row["allocation"], row["regime"], row["pair"])].append(row["effect_local_minus_merge"])
        for factor in ("source_count", "allocation", "regime"):
            by_factor[(factor, row[factor], row["pair"])].append(row["effect_local_minus_merge"])
            if row["mae_effect_local_minus_merge"] is not None:
                mae_by_factor[(factor, row[factor], row["pair"])].append(row["mae_effect_local_minus_merge"])
        if row["mae_effect_local_minus_merge"] is not None:
            mae_by_cell[(row["source_count"],row["allocation"],row["regime"],row["pair"])].append(row["mae_effect_local_minus_merge"])
    def spread(values):
        return {"eligible_realizations": len(values), "mean_effect": statistics.mean(values) if values else None,
                "min_effect": min(values) if values else None, "q25_effect": quantile(values, .25),
                "median_effect": quantile(values, .5), "q75_effect": quantile(values, .75),
                "max_effect": max(values) if values else None}
    csv_out(out / "SYNTHETIC_CELL_CONTRASTS.csv", [
        {"source_count": a, "allocation": b, "regime": c, "pair": p, **spread(by_cell[(a,b,c,p)])}
        for a,b,c in sorted(cells) for p in PAIRS])
    factor_levels = (("source_count", config["synthetic"]["source_counts"]),
                     ("allocation", config["synthetic"]["allocations"]),
                     ("regime", config["synthetic"]["regimes"]))
    csv_out(out / "SYNTHETIC_FACTOR_CONTRASTS.csv", [
        {"factor": factor, "level": level, "pair": pair, **spread(by_factor[(factor, level, pair)])}
        for factor, levels in factor_levels for level in levels for pair in PAIRS])
    csv_out(out / "SYNTHETIC_CELL_MAE.csv", [
        {"source_count": a, "allocation": b, "regime": c, "pair": p, **spread(mae_by_cell[(a,b,c,p)])}
        for a,b,c in sorted(cells) for p in PAIRS])
    csv_out(out / "SYNTHETIC_FACTOR_MAE.csv", [
        {"factor": factor, "level": level, "pair": pair, **spread(mae_by_factor[(factor, level, pair)])}
        for factor, levels in factor_levels for level in levels for pair in PAIRS])
    result = {"schema": "phase6.synthetic.v1", "factor_cells": len(cells), "realizations": len(files),
              "contracts": len(case_ids), "method_rows": 64800, "source_counts": config["synthetic"]["source_counts"],
              "allocations": config["synthetic"]["allocations"], "regimes": config["synthetic"]["regimes"],
              "seeds_per_cell": 10, "dependence": "the same declared seed IDs are reused across factor cells",
              "pair_names": list(PAIRS)}
    json_out(out / "SYNTHETIC_SUMMARY.json", result)
    return result


def local_analysis(files, out, config):
    stats = defaultdict(Metrics)
    counts = Counter()
    case_ids = set()
    with ZipCSV(out / "LOCAL_CASE_METHODS.zip", METHOD_FIELDS) as ledger:
        for path in files:
            record = json.loads(path.read_bytes())
            unit = record["unit_id"]
            seed = int(unit.rsplit(":", 1)[1])
            if seed not in config["secondary"]["final_seed_ids"] or record["payload"]["successful_requests"] != 400:
                fail("controlled local seed/request coverage mismatch")
            for case in record["payload"]["cases"]:
                if case["case_id"] in case_ids:
                    fail("duplicate controlled local case")
                case_ids.add(case["case_id"])
                threshold, target_text, truth = validate_case_record(case, unit, "secondary", config)
                expected_alignment = "exact_edge" if threshold == 10 else "fixed_classic_layout_interpolation"
                if case["alignment"] != expected_alignment or case["counter_200ms"] != "UNSUPPORTED_THRESHOLD":
                    fail("controlled local alignment/counter label mismatch")
                counts[case["oracle"]["status"]] += 1
                for method in case["methods"]:
                    ledger.write(method_row("secondary", unit, case, method, threshold, target_text, {"seed": seed}))
                    for key in ((seed, method["method_id"], "ALL", "ALL"),
                                (seed, method["method_id"], threshold, target_text),
                                ("ALL", method["method_id"], "ALL", "ALL"),
                                ("ALL", method["method_id"], threshold, target_text)):
                        stats[key].add(truth, case["oracle"]["status"], method, Fraction(target_text))
        if ledger.count != 540 or len(case_ids) != 30:
            fail("controlled local method/case count mismatch")
    csv_out(out / "LOCAL_METHOD_MATRIX.csv", metrics_table(stats,
            ("seed", "method_id", "threshold_ms", "target")))
    result = {"schema": "phase6.local.v1", "realizations": 3, "requests_per_realization": 400,
              "contracts": len(case_ids), "method_rows": 540, "oracle_classes": dict(counts),
              "domain": "controlled measured Mac service, not an external production trace",
              "per_request_latencies_exported": False}
    json_out(out / "LOCAL_SUMMARY.json", result)
    return result


def temporal_analysis(files, out, config):
    windows = []
    pairs = []
    snapshots = []
    realization_rows = []
    examples = []
    all_status = Counter()
    exclusion = Counter()
    for path in files:
        record = json.loads(path.read_bytes())
        unit = record["unit_id"]
        payload = record["payload"]
        scenario, sources, seed = payload["scenario_id"], payload["source_count"], payload["seed"]
        if (scenario not in config["temporal"]["scenario_types"] or
                sources not in config["temporal"]["source_counts"] or
                seed not in config["temporal"]["final_seeds"] or len(payload["windows"]) != 9):
            fail("temporal realization identity/coverage mismatch")
        local_counts = Counter()
        for w in payload["windows"]:
            oracle = w["oracle"]
            if (w["case_id"] != f"{unit}:{w['phase']}:w{w['lookback_seconds']}" or
                    w["phase"] not in config["temporal"]["phases"] or
                    w["lookback_seconds"] not in config["temporal"]["lookbacks_seconds"]):
                fail("temporal window identity mismatch")
            status = w["engine_status"]
            all_status[status] += 1
            local_counts[status] += 1
            truth_status = oracle["status"]
            truth = ratio(oracle["compliance"]) if oracle["n"] else None
            if oracle["n"] and truth != Fraction(oracle["k"], oracle["n"]):
                fail("temporal oracle rational mismatch")
            if oracle["n"] and truth_status != ("PASS" if truth >= Fraction(19, 20) else "BREACH"):
                fail("temporal oracle decision mismatch")
            engine = w["engine"]
            if status == "VALUE" and (engine["status"] != "VALUE" or
                    engine["point_decision"] != w["point_decision"] or truth_status not in {"PASS", "BREACH"}):
                fail("temporal VALUE decision/guard mismatch")
            if status.startswith("GUARD") and w["point_decision"] in {"PASS", "BREACH"}:
                fail("guarded temporal estimate mislabeled as decision")
            merge = w["merge_first_rate"]
            merge_engine = merge.get("engine", {})
            cause = temporal_pair_cause(status, truth_status, merge)
            exclusion[cause] += 1
            merge_decision = merge_engine.get("point_decision")
            if cause == "ELIGIBLE" and merge_decision not in {"PASS", "BREACH"}:
                fail("eligible merge lacks decision")
            diag = w["sample_diagnostics"]
            intervals = [v for item in diag.values() for v in item["intervals_seconds"]]
            coverage = w["query"]["coverage"]
            row = {"case_id": w["case_id"], "unit_id": unit, "scenario_type": scenario,
                   "source_count": sources, "seed": seed, "phase": w["phase"],
                   "lookback_seconds": w["lookback_seconds"],
                   "event_start_inclusive": w["event_window"]["start_inclusive"],
                   "event_end_exclusive": w["event_window"]["end_exclusive"],
                   "oracle_status": truth_status, "oracle_k": oracle["k"], "oracle_n": oracle["n"],
                   "oracle_fraction": float(truth) if truth is not None else None,
                   "local_status": status, "local_engine_status": engine["status"],
                   "local_value": engine.get("value"), "local_decision": w["point_decision"],
                   "local_wrong": int(w["point_decision"] != truth_status) if status == "VALUE" else None,
                   "local_point_signed_error": engine["value"] - float(truth) if status == "VALUE" and truth is not None else None,
                   "numerator_status": w["numerator"]["status"], "numerator_value": w["numerator"].get("value"),
                   "denominator_status": w["denominator"]["status"], "denominator_value": w["denominator"].get("value"),
                   "coverage_reason": coverage["reason"], "coverage_returned_sources": coverage["returned_source_count"],
                   "membership_reason": w["telemetry_event_coverage"]["reason"],
                   "represented_missing_events": w["telemetry_event_coverage"]["missing_count"],
                   "represented_duplicate_events": w["telemetry_event_coverage"]["duplicate_count"],
                   "reset_sample_in_window": w["reset_sample_in_window"],
                   "sources_with_rate_pair": sum(x["has_rate_pair"] for x in diag.values()),
                   "max_sample_gap_seconds": max(intervals) if intervals else None,
                   "negative_sample_deltas": sum(x["negative_delta_seen"] for x in diag.values()),
                   "warning_count": len(engine["warnings"]) + len(coverage["warnings"]),
                   "info_count": len(engine["infos"]) + len(coverage["infos"]),
                   "merge_status": merge_engine.get("status", merge.get("status")),
                   "merge_value": merge_engine.get("value"), "merge_decision": merge_decision,
                   "pair_eligibility": cause,
                   "merge_wrong": int(merge_decision != truth_status) if cause == "ELIGIBLE" else None}
            windows.append(row)
            pairs.append({key: row[key] for key in ("case_id", "unit_id", "scenario_type", "source_count",
                         "seed", "phase", "lookback_seconds", "oracle_status", "local_status",
                         "local_decision", "merge_status", "merge_decision", "pair_eligibility",
                         "local_wrong", "merge_wrong")})
            snapshot = w["cumulative_snapshot_diagnostics"]
            for order in ("source_local", "merge_first"):
                item = snapshot.get(order, {})
                e = item.get("engine", {})
                snapshots.append({"case_id": w["case_id"], "order": order,
                                  "diagnostic_status": snapshot.get("status"),
                                  "engine_status": e.get("status", snapshot.get("status")),
                                  "value": e.get("value"), "point_decision": e.get("point_decision"),
                                  "warning_count": len(e.get("warnings", [])), "info_count": len(e.get("infos", [])),
                                  "rate_truth_comparison": "NOT_APPLICABLE_CUMULATIVE_SNAPSHOT"})
            if status == "VALUE" and truth_status == "PASS" and w["point_decision"] == "BREACH":
                examples.append({"case_id": w["case_id"], "unit_id": unit, "unit_sha256": digest(path),
                                 "oracle": oracle, "local_engine": engine, "coverage": coverage,
                                 "merge_first_rate": merge, "membership": w["telemetry_event_coverage"],
                                 "sample_diagnostics": diag,
                                 "selection_rule": "lexicographically first false-breach case, not chosen by effect size"})
        realization_rows.append({"unit_id": unit, "scenario_type": scenario, "source_count": sources,
                                 "seed": seed, "windows": 9, "value": local_counts["VALUE"],
                                 "guarded": sum(v for k,v in local_counts.items() if k.startswith("GUARD")),
                                 "other_nonvalue": 9 - local_counts["VALUE"] - sum(v for k,v in local_counts.items() if k.startswith("GUARD"))})
    if len(windows) != 756 or len(set(row["case_id"] for row in windows)) != 756:
        fail("temporal window count/identity mismatch")
    if exclusion["ELIGIBLE"] != 498:
        fail("temporal paired eligible count mismatch")
    windows.sort(key=lambda row: row["case_id"])
    pairs.sort(key=lambda row: row["case_id"])
    snapshots.sort(key=lambda row: (row["case_id"], row["order"]))
    csv_out(out / "TEMPORAL_WINDOWS.csv", windows)
    csv_out(out / "TEMPORAL_PAIRS.csv", pairs)
    csv_out(out / "TEMPORAL_SNAPSHOTS.csv", snapshots)
    csv_out(out / "TEMPORAL_REALIZATIONS.csv", sorted(realization_rows, key=lambda row: row["unit_id"]))
    def aggregate(rows, labels):
        grouped = defaultdict(list)
        for row in rows:
            grouped[tuple(row[key] for key in labels)].append(row)
        result = []
        for key, group in sorted(grouped.items()):
            statuses = Counter(x["local_status"] for x in group)
            defined = [x for x in group if x["oracle_status"] in {"PASS", "BREACH"}]
            decided = [x for x in defined if x["local_status"] == "VALUE"]
            eligible = [x for x in group if x["pair_eligibility"] == "ELIGIBLE"]
            result.append({**dict(zip(labels, key)), "planned_windows": len(group),
                           "oracle_defined": len(defined), "oracle_empty_or_undefined": len(group)-len(defined),
                           "value": statuses["VALUE"], "guard_incomplete": statuses["GUARD_INCOMPLETE_RATE_COVERAGE"],
                           "guard_duplicate": statuses["GUARD_DUPLICATE_EVENT_COVERAGE"],
                           "guard_reset": statuses["GUARD_COUNTER_RESET"], "nan": statuses["NAN"],
                           "oracle_undefined_status": statuses["ORACLE_UNDEFINED"],
                           "local_correct": sum(x["local_wrong"] == 0 for x in decided),
                           "local_false_breach": sum(x["oracle_status"] == "PASS" and x["local_wrong"] == 1 for x in decided),
                           "local_missed_breach": sum(x["oracle_status"] == "BREACH" and x["local_wrong"] == 1 for x in decided),
                           "local_conditional_error": div(sum(x["local_wrong"] for x in decided), len(decided)),
                           "local_mean_signed_point_error": div(sum(x["local_point_signed_error"] for x in decided), len(decided)),
                           "mean_numerator": div(sum(x["numerator_value"] for x in group if x["numerator_value"] is not None),
                                                 sum(x["numerator_value"] is not None for x in group)),
                           "mean_denominator": div(sum(x["denominator_value"] for x in group if x["denominator_value"] is not None),
                                                   sum(x["denominator_value"] is not None for x in group)),
                           "coverage_complete": sum(x["coverage_reason"] == "COMPLETE" for x in group),
                           "coverage_missing": sum(x["coverage_reason"] == "MISSING_SOURCE_LABEL" for x in group),
                           "coverage_duplicate": sum(x["coverage_reason"] == "DUPLICATE_SOURCE_LABEL" for x in group),
                           "represented_missing_events": sum(x["represented_missing_events"] for x in group),
                           "represented_duplicate_events": sum(x["represented_duplicate_events"] for x in group),
                           "warnings": sum(x["warning_count"] for x in group), "infos": sum(x["info_count"] for x in group),
                           "paired_rate_windows": len(eligible),
                           "paired_local_wrong": sum(x["local_wrong"] for x in eligible),
                           "paired_merge_wrong": sum(x["merge_wrong"] for x in eligible)})
        return result
    csv_out(out / "TEMPORAL_STRATA.csv", aggregate(windows,
            ("scenario_type", "phase", "lookback_seconds", "source_count")))
    csv_out(out / "TEMPORAL_SCENARIOS.csv", aggregate(windows, ("scenario_type",)))
    json_out(out / "TEMPORAL_COUNTEREXAMPLES.json", sorted(examples, key=lambda x: x["case_id"])[:3])
    result = {"schema": "phase6.temporal.v1", "realizations": 84, "planned_windows": 756,
              "engine_status_counts": dict(all_status), "pair_eligibility_counts": dict(exclusion),
              "local_value_confusion": {f"{truth}->{decision}": sum(x["oracle_status"] == truth and
                  x["local_decision"] == decision and x["local_status"] == "VALUE" for x in windows)
                  for truth in ("PASS", "BREACH") for decision in ("PASS", "BREACH")},
              "paired_rate_confusion": {f"{truth}:local_{local}:merge_{merge}": sum(
                  x["oracle_status"] == truth and x["local_decision"] == local and x["merge_decision"] == merge and
                  x["pair_eligibility"] == "ELIGIBLE" for x in windows)
                  for truth in ("PASS", "BREACH") for local in ("PASS", "BREACH") for merge in ("PASS", "BREACH")},
              "truth_interval": "[start,end)", "promql_sample_interval": "(end-W,end]",
              "rate_extrapolation": "PromQL rate extrapolation retained; windows overlap and are correlated",
              "guard_interpretation": "abstention/availability, not proof of prevented errors"}
    json_out(out / "TEMPORAL_SUMMARY.json", result)
    return result


def resource_analysis(files, run_root, out, config):
    runs = []
    timings = defaultdict(lambda: defaultdict(list))
    with (run_root / "resource/QUERY_TIMINGS.csv").open(newline="") as handle:
        for row in csv.DictReader(handle):
            timings[(row["workload"], row["run_id"])][row["kind"]].append(float(row["milliseconds"]))
    if sum(len(v) for kinds in timings.values() for v in kinds.values()) != 5670:
        fail("resource timing CSV row count mismatch")
    diagnostics = []
    run_rows = []
    group_runs = defaultdict(dict)
    bound_checks = 0
    diag_status = Counter()
    for path in files:
        record = json.loads(path.read_bytes())
        run = record["payload"]["run"]
        if record["payload"]["status"] != "COMPLETE" or run["status"] != "PASS":
            fail("resource run incomplete")
        mode, seed, arm = run["workload_label"], run["seed"], run["arm"]
        if (mode not in config["resource"]["workloads"] or seed not in config["resource"]["final_seeds"] or
                arm not in config["resource"]["arms"] or run["source_count"] != 16 or run["frames"] != 24 or
                run["total_events"] != 24576):
            fail("resource frozen factor/workload mismatch")
        if arm in group_runs[(mode, seed)]:
            fail("duplicate resource arm")
        group_runs[(mode, seed)][arm] = run
        runs.append(run)
        kinds = timings[(mode, run["run_id"])]
        if (len(kinds["warmup"]) != 5 or len(kinds["timed"]) != 30 or
                len(kinds["local_warmup"]) != (0 if arm in {"classic_aligned", "counter_200ms"} else 5) or
                len(kinds["local_timed"]) != run["local_query_timed_count"] or
                len(kinds["local_timed"]) != (0 if arm in {"classic_aligned", "counter_200ms"} else 30)):
            fail("resource comparable repetition count mismatch")
        if len(kinds["local_first"]) != (0 if arm in {"classic_aligned", "counter_200ms"} else 1):
            fail("resource first local query count mismatch")
        if (abs(statistics.median(kinds["timed"]) - run["warm_p50_ms"]) > 1e-9 or
                abs(sorted(kinds["timed"])[28] - run["warm_p95_ms"]) > 1e-9 or
                any(abs(a-b) > 1e-9 for a,b in zip(kinds["local_timed"], run["local_query_timed_ms"]))):
            fail("resource timing CSV vs unit metrics mismatch")
        if (run["accepted_histograms"] + run["accepted_samples"] <= 0 or
                run["count_value"] != run["total_events"] or
                Fraction(run["oracle_good"], run["oracle_total"]) != ratio(run["oracle_fraction"])):
            fail("resource acceptance/count/oracle mismatch")
        cpu_ingest = run["server_cpu_ingest_user_seconds"] + run["server_cpu_ingest_system_seconds"]
        cpu_query = run["server_cpu_query_user_seconds"] + run["server_cpu_query_system_seconds"]
        run_rows.append({"workload": mode, "seed": seed, "arm": arm, "run_id": run["run_id"],
                         "input_sha256": run["input_sha256"], "base_timestamp_ms": run["base_timestamp_ms"],
                         "sources": run["source_count"], "frames": run["frames"], "events": run["total_events"],
                         "accepted_samples": run["accepted_samples"], "accepted_histograms": run["accepted_histograms"],
                         "wire_uncompressed_bytes": run["payload_uncompressed_bytes"],
                         "wire_snappy_bytes": run["payload_snappy_bytes"],
                         "snapshot_logical_bytes": run["snapshot_logical_bytes_including_head_and_blocks"],
                         "live_block_bytes": run["live_tsdb_before_snapshot"]["block_bytes"],
                         "live_block_intervals": json.dumps([[b["min_time_ms"],b["max_time_ms"]]
                                                       for b in run["live_tsdb_before_snapshot"]["blocks"]]),
                         "encoding_wall_seconds": run["encoding_wall_seconds"],
                         "ingestion_wall_seconds": run["ingestion_wall_seconds"],
                         "server_cpu_ingest_seconds": cpu_ingest, "server_cpu_query_seconds": cpu_query,
                         "rss_baseline_bytes": run["rss_baseline_bytes"],
                         "rss_post_ingest_bytes": run["rss_post_ingest_bytes"],
                         "rss_sampled_peak_bytes": run["rss_sampled_peak_bytes"],
                         "first_primary_query_ms": run["first_primary_query_ms"],
                         "primary_steady_p50_ms": run["warm_p50_ms"], "primary_steady_p95_ms": run["warm_p95_ms"],
                         "local_first_query_ms": kinds["local_first"][0] if kinds["local_first"] else None,
                         "local_steady_p50_ms": statistics.median(kinds["local_timed"]) if kinds["local_timed"] else None,
                         "local_steady_p95_ms": sorted(kinds["local_timed"])[28] if kinds["local_timed"] else None,
                         "primary_value_200ms": run["primary_value"], "oracle_fraction_200ms": float(ratio(run["oracle_fraction"])),
                         "primary_abs_error_200ms": abs(run["point_minus_oracle"]),
                         "occupied_bins": "UNAVAILABLE_NOT_RECORDED", "logical_boundaries": "UNAVAILABLE_NOT_RECORDED"})
        if len(run["accuracy_matrix"]) != 20:
            fail("resource accuracy matrix incomplete")
        for item in run["accuracy_matrix"]:
            threshold, target = item["threshold_ms"], Fraction(item["target"])
            if threshold not in (100,150,175,200,300) or target not in (Fraction(95,100), Fraction(99,100)):
                fail("resource diagnostic cutoff/target changed")
            truth = Fraction(item["oracle_good"], item["oracle_total"])
            if ratio(item["oracle_fraction"]) != truth or item["oracle_decision"] != (
                    "PASS" if truth >= target else "BREACH"):
                fail("resource diagnostic truth mismatch")
            lower, upper = item["model_count_lower"], item["model_count_upper"]
            if lower is not None:
                if upper is None or not 0 <= lower <= item["oracle_good"] <= upper <= item["oracle_total"]:
                    fail("resource count-bound containment failure")
                bound_checks += 1
            e = item["engine"]
            diag_status[e["status"]] += 1
            if e["status"] == "VALUE":
                if e["value"] is None or not math.isfinite(e["value"]) or not 0 <= e["value"] <= 1 or item["point_decision"] != (
                        "PASS" if e["value"] >= float(target) else "BREACH"):
                    fail("resource point/decision mismatch")
            elif e["status"] != "UNSUPPORTED_THRESHOLD" or arm != "counter_200ms" or threshold == 200 or item["point_decision"] is not None:
                fail("resource unsupported diagnostic mismatch")
            diagnostics.append({"workload": mode, "seed": seed, "arm": arm, "order": item["order"],
                                "threshold_ms": threshold, "target": item["target"],
                                "oracle_good": item["oracle_good"], "oracle_total": item["oracle_total"],
                                "oracle_fraction": float(truth), "oracle_decision": item["oracle_decision"],
                                "engine_status": e["status"], "engine_value": e["value"],
                                "point_decision": item["point_decision"],
                                "point_wrong": int(item["point_decision"] != item["oracle_decision"]) if e["status"] == "VALUE" else None,
                                "point_abs_error": abs(e["value"] - float(truth)) if e["status"] == "VALUE" else None,
                                "model_count_lower": lower, "model_count_upper": upper,
                                "model_bound_width_fraction": (upper-lower)/item["oracle_total"] if lower is not None else None,
                                "timed_primary_cost": False})
    if len(runs) != 90 or len(group_runs) != 10 or len(diagnostics) != 1800 or bound_checks != 1600:
        fail("resource run/diagnostic/bound count mismatch")
    for key, arms in group_runs.items():
        if set(arms) != set(config["resource"]["arms"]) or len({r["input_sha256"] for r in arms.values()}) != 1 or len({
                r["base_timestamp_ms"] for r in arms.values()}) != 1:
            fail("resource matched group identity mismatch")
    pair_rows = []
    for (mode, seed), arms in sorted(group_runs.items()):
        classic = arms["classic_aligned"]
        for arm, run in sorted(arms.items()):
            if arm == "classic_aligned":
                continue
            check = block_pair(run, classic)
            if not check["eligible"]:
                fail("resource matched pair ineligible")
            pair_rows.append({"workload": mode, "seed": seed, "arm": arm, "baseline": "classic_aligned",
                              "matched_covered_frames": ",".join(map(str,check["covered_frames"])),
                              "block_byte_difference": check["block_byte_difference"],
                              "block_byte_ratio": div(run["live_tsdb_before_snapshot"]["block_bytes"],
                                                      classic["live_tsdb_before_snapshot"]["block_bytes"]),
                              "snapshot_byte_difference": run["snapshot_logical_bytes_including_head_and_blocks"] - classic["snapshot_logical_bytes_including_head_and_blocks"],
                              "wire_snappy_byte_difference": run["payload_snappy_bytes"] - classic["payload_snappy_bytes"],
                              "primary_steady_p50_ms_difference": run["warm_p50_ms"] - classic["warm_p50_ms"],
                              "primary_steady_p50_ms_ratio": div(run["warm_p50_ms"],classic["warm_p50_ms"]),
                              "primary_200ms_abs_error_difference": abs(run["point_minus_oracle"]) - abs(classic["point_minus_oracle"])})
    previous = json.loads((run_root / "resource/RESOURCE_RESULTS.json").read_bytes())
    prior_pairs = {(x["workload"],x["seed"],x["arm"]):x for x in previous["block_pair_checks"]}
    if len(pair_rows) != 80 or len(prior_pairs) != 80 or any(
            row["block_byte_difference"] != prior_pairs[(row["workload"],row["seed"],row["arm"])]["block_byte_difference"]
            for row in pair_rows):
        fail("resource pair reproduction differs")
    csv_out(out / "RESOURCE_RUNS.csv", sorted(run_rows,key=lambda x:(x["workload"],x["seed"],x["arm"])))
    csv_out(out / "RESOURCE_PAIR_TRADEOFFS.csv", pair_rows)
    csv_out(out / "RESOURCE_DIAGNOSTICS.csv", sorted(diagnostics,key=lambda x:(x["workload"],x["seed"],x["arm"],x["threshold_ms"],x["target"],x["order"])))
    measures = ("wire_uncompressed_bytes", "wire_snappy_bytes", "snapshot_logical_bytes", "live_block_bytes",
                "encoding_wall_seconds", "ingestion_wall_seconds", "server_cpu_ingest_seconds",
                "server_cpu_query_seconds", "rss_baseline_bytes", "rss_post_ingest_bytes", "rss_sampled_peak_bytes",
                "first_primary_query_ms", "primary_steady_p50_ms", "primary_steady_p95_ms",
                "local_steady_p50_ms", "local_steady_p95_ms", "primary_abs_error_200ms")
    summary_rows = []
    for mode in config["resource"]["workloads"]:
        for arm in config["resource"]["arms"]:
            selected = [r for r in run_rows if r["workload"] == mode and r["arm"] == arm]
            for metric in measures:
                values = [r[metric] for r in selected if r[metric] is not None]
                summary_rows.append({"workload": mode, "arm": arm, "metric": metric,
                                     "run_replicates": len(values), "median": quantile(values,.5),
                                     "min": min(values) if values else None, "q25": quantile(values,.25),
                                     "q75": quantile(values,.75), "max": max(values) if values else None})
    csv_out(out / "RESOURCE_SUMMARY.csv", summary_rows)
    result = {"schema": "phase6.resource.v1", "matched_groups": 10, "runs": 90,
              "matched_block_pairs": len(pair_rows), "diagnostic_cells": len(diagnostics),
              "diagnostic_status": dict(diag_status), "model_count_bound_checks": bound_checks,
              "bound_violations": 0, "timing_csv_rows": 5670,
              "native_local_order_runs": 70, "measured_repeats_per_order": 30, "warmups_per_order": 5,
              "timing_clarification": "frozen code executes 30 local repeats; config value 10 is stale metadata",
              "first_query_caveat": "first observed query, not proven cache-cold",
              "storage_caveat": "live block and logical snapshot bytes are distinct; no disk double-count"}
    json_out(out / "RESOURCE_SUMMARY.json", result)
    return result


def verify_context(run, config_sha, plan):
    if validate(freeze=True)["validated_cases"] != 31276 or digest(ART / "FREEZE_MANIFEST.json") != FREEZE:
        fail("frozen manifest/plan validation failed")
    for name, expected in (("HistMergeBench_Phase4FH_Review.zip",
                            "fd8298ed8b4b26d79c78832254fd794c6248f72d84ebb0d2e543dbb8468fd39a"),
                           ("artifacts/phase5_results/HistMergeBench_Phase5_Results_Review.zip", REVIEW_SHA)):
        if digest(ROOT / name) != expected:
            fail("prior review ZIP changed: " + name)
    if json.loads((run / "DOMAIN_STATUS.json").read_bytes())["domains"] != {d:"COMPLETE" for d in DOMAINS}:
        fail("one or more Phase 5 domains incomplete")
    context = json.loads((run / "DOMAIN_CONTEXT.json").read_bytes())
    if context["run_id"] != RUN_ID or context["freeze_sha256"] != FREEZE or context["config_sha256"] != config_sha:
        fail("Phase 5 context identity mismatch")
    expected = expected_domains(plan)
    ledgers = {}
    for domain in DOMAINS:
        directory = run / domain
        recorded = json.loads((directory / "DOMAIN_LEDGER.json").read_bytes())
        expected_record = json.loads((directory / "EXPECTED_UNITS.json").read_bytes())
        if expected_record["units"] != expected[domain] or expected_record["freeze_sha256"] != FREEZE:
            fail("expected unit manifest mismatch: " + domain)
        if recorded["status"] != "COMPLETE" or recorded["run_id"] != RUN_ID or recorded["freeze_sha256"] != FREEZE:
            fail("domain ledger identity/status mismatch: " + domain)
        if recorded["expected_units"] != len(expected[domain]) or recorded["expected_cases"] != sum(map(len, expected[domain].values())):
            fail("domain expected case accounting mismatch: " + domain)
        if recorded["status_counts"] != {"COMPLETE": len(expected[domain]), "FAILED":0,"UNAVAILABLE":0,"NOT_STARTED":0}:
            fail("domain unit status accounting mismatch: " + domain)
        if len(recorded["units"]) != len(expected[domain]):
            fail("domain unit ledger length mismatch")
        for (unit, case_ids), row in zip(expected[domain].items(), recorded["units"]):
            if row["unit_id"] != unit or row["case_ids"] != case_ids or row["status"] != "COMPLETE":
                fail("domain unit/case ID mismatch: " + domain)
            path = directory / row["path"]
            if row["path"] != unit.replace(":","__")+".json" or path.is_symlink() or not path.is_file():
                fail("unsafe/missing domain unit path")
            if path.stat().st_size != row["bytes"] or digest(path) != row["sha256"]:
                fail("domain unit hash mismatch")
            result = validate_unit(path, config_sha, unit, RUN_ID)
            payload = result["payload"]
            actual = ([c["case_id"] for c in payload["cases"]] if domain in {"primary","synthetic","secondary"}
                      else [w["case_id"] for w in payload["windows"]] if domain == "temporal" else [unit])
            if actual != case_ids:
                fail("domain case/window identity mismatch: " + domain)
        ledgers[domain] = recorded
    primary = json.loads((run / "primary/RUN_MANIFEST.json").read_bytes())
    if (primary["run_id"] != RUN_ID or primary["freeze_sha256"] != FREEZE or
            primary["expected_file_ids"] != list(TT_IDS) or primary["expected_cases"] != 26800 or
            primary["actual_method_rows"] != 482400 or len(primary["units"]) != 2680):
        fail("primary run manifest identity/count mismatch")
    for a,b in zip(primary["units"],ledgers["primary"]["units"]):
        if any(a[k] != b[k] for k in ("unit_id","path","status","bytes","sha256")):
            fail("primary run manifest/ledger mismatch")
    return ledgers


def make_findings(out, primary, synthetic, temporal, resource, local):
    matrix = rows_csv(out / "LOCAL_METHOD_MATRIX.csv")
    def method(method_id):
        return next(x for x in matrix if x["seed"] == "ALL" and x["threshold_ms"] == "ALL" and x["method_id"] == method_id)
    local_left, local_right = method("hetero_custom_local"), method("hetero_custom_merge")
    factor = rows_csv(out / "SYNTHETIC_FACTOR_CONTRASTS.csv")
    het = [x for x in factor if x["pair"] == "hetero_custom"]
    factor_mae = rows_csv(out / "SYNTHETIC_FACTOR_MAE.csv")
    het_mae = [x for x in factor_mae if x["pair"] == "hetero_custom"]
    temporal_scenarios = rows_csv(out / "TEMPORAL_SCENARIOS.csv")
    false_scenarios = [(x["scenario_type"],int(x["local_false_breach"])) for x in temporal_scenarios
                       if int(x["local_false_breach"])]
    report = (
        "# Phase 6 findings — HistMergeBench Paper 13\n\n"
        "This is analysis of the frozen `phase5-final-v1` benchmark, not a manuscript or a new method. "
        "All 3,343 indexed Phase 5 files, 3,217 unit receipts/ledgers and 31,276 planned case/run IDs passed the audit. "
        "The audit validates stored aggregate outputs; it does not reconstruct third-party raw requests.\n\n"
        "## RQ1–RQ2: fixed histogram decisions\n\n"
        f"The preregistered Train-Ticket file-level local-minus-merge risk difference is {primary['effect_local_minus_merge']*100:.4f} pp "
        f"(95% percentile file bootstrap {primary['bootstrap_ci95'][0]*100:.4f} to {primary['bootstrap_ci95'][1]*100:.4f} pp). "
        f"Local was wrong in {primary['counts']['local_wrong']}/26,800 both-decided cells; merge in {primary['counts']['merge_wrong']}/26,800. "
        f"The net reduction is {primary['counts']['merge_wrong']-primary['counts']['local_wrong']} decisions; "
        "PRIMARY_JOINT.csv distinguishes gross discordance and both-wrong cells. "
        f"The sign-flip Monte Carlo p is {primary['sign_flip_two_sided_p']:.8f}, with resolution 1/10,001, "
        "conditional on exchangeable file-effect signs under the sharp symmetric null. "
        "All 268 file effects are negative, and the predeclared practical threshold is 5 pp. "
        "Files, cohorts and contracts can be dependent; the 26,800 cells are not independent replicates.\n\n"
        f"False breaches: local {primary['counts']['fp_local']} and merge {primary['counts']['fp_merge']} among "
        f"{primary['counts']['pass']} true-PASS paired cells. Missed breaches: local {primary['counts']['fn_local']} "
        f"and merge {primary['counts']['fn_merge']} among {primary['counts']['breach']} true-BREACH cells. "
        f"Gross discordance comprises {primary['joint']['PASS:local_only_correct']} true-PASS cells where only local "
        f"was correct and {primary['joint']['BREACH:merge_only_correct']} true-BREACH cells where only merge was correct; "
        f"{primary['joint']['PASS:both_wrong']} true-PASS cells were wrong under both. "
        "The two local missed-breach case IDs and their exact truth, points and bounds are in "
        "PRIMARY_MISSED_BREACH_CASES.json. Four predeclared secondary contrasts are descriptive; "
        "no secondary p-values were computed. Method and cutoff comparisons retain unsupported and "
        "indeterminate outcomes; counter_200ms is meaningful only at 200 ms, and mixed custom/exp merge is unavailable.\n\n"
        "## RQ1–RQ2: controlled mechanism and measured-local stress test\n\n"
        f"The factorial covers {synthetic['factor_cells']} cells with ten declared seeds each. "
        "SYNTHETIC_SEED_EFFECTS.csv and factor/cell summaries show matched local-minus-merge effects "
        "without pooling reused seed IDs as independent factor-cell observations. "
        f"Heterogeneous custom factor-level mean decision effects span {min(float(x['mean_effect']) for x in het)*100:.2f} "
        f"to {max(float(x['mean_effect']) for x in het)*100:.2f} pp, so the primary decision pattern does not recur "
        "in these controlled cells. Its point MAE local-minus-merge factor means span "
        f"{min(float(x['mean_effect']) for x in het_mae)*100:.2f} to "
        f"{max(float(x['mean_effect']) for x in het_mae)*100:.2f} compliance pp. "
        f"In the three controlled measured-local realizations, hetero custom local and merge each have "
        f"{local_left['wrong']} and {local_right['wrong']} wrong decisions, respectively, among 30 contracts. "
        "This lack of a custom-order benefit in the local stress test limits external-validity claims. "
        "All uniform exponential and mixed exponential local/merge point decisions were correct in these "
        "30 contracts; the 200 ms counter and mixed custom/exp merge were unsupported throughout. "
        "The fixed classic uses interpolation except at the 10 ms edge. These controlled outcomes "
        "are not evidence for an external production fleet.\n\n"
        "## RQ4: migration windows and rate coverage\n\n"
        f"Among 756 planned windows, {temporal['engine_status_counts'].get('VALUE',0)} local rates were VALUE; "
        f"{sum(v for k,v in temporal['engine_status_counts'].items() if k.startswith('GUARD'))} were guarded. "
        f"False-breach VALUE windows by scenario: {false_scenarios}. "
        f"Exactly {temporal['pair_eligibility_counts']['ELIGIBLE']} windows have an eligible local/merge-first "
        "rate comparison; exclusions remain explicit. Guards mark unavailable decisions, not errors proved prevented. "
        "Raw truth uses [start,end), PromQL samples (end-W,end], with rate extrapolation. Overlapping "
        "lookbacks are correlated; cumulative snapshots are separate diagnostics.\n\n"
        "## RQ3: matched resource tradeoffs\n\n"
        f"All {resource['runs']} runs passed; {resource['matched_block_pairs']}/80 arm-vs-classic live-block "
        f"pairs matched coverage, and {resource['model_count_bound_checks']} cumulative count-bound checks "
        "contained exact truth. RESOURCE_PAIR_TRADEOFFS.csv preserves each seed/workload pair, and "
        "RESOURCE_RUNS.csv separates Snappy wire bytes, logical snapshot bytes, matched live blocks, "
        "RSS, CPU and query timing. The 30 timed queries per comparable order are within-run repetitions. "
        "Five matched seeds per workload support descriptive tradeoffs, not a population cost ranking, "
        "throughput claim or cache-cold first-query claim. Occupied bins were not recorded by the live resource run.\n\n"
        "## Scope and threats\n\n"
        "Train-Ticket source splitting is synthetic and cohorts follow file order, not observed outage time. "
        "Cutoffs, layouts and synthetic distributions were fixed. Model bounds and live engine rates have "
        "different semantics. Temporal guards trade availability for decision eligibility; windows overlap. "
        "The resource work used five matched seeds per workload, and the measured-local service has only "
        "three controlled realizations on one Mac. Literature and novelty positioning belongs to Phase 7.\n")
    (out / "FINDINGS_REPORT.md").write_text(report)
    claims = [
        ("primary paired RD", "268 Train-Ticket files; 100 paired cells/file", "PRIMARY_REANALYSIS.json; PRIMARY_FILE_EFFECTS.csv", "local minus merge", primary["effect_local_minus_merge"], primary["bootstrap_ci95"], "file dependence; sign-flip assumption"),
        ("primary false breaches", f"{primary['counts']['pass']} true-PASS paired cases", "PRIMARY_JOINT.csv; PRIMARY_METHOD_MATRIX.csv", "local minus merge", primary["counts"]["fp_local"]-primary["counts"]["fp_merge"], "descriptive counts", "not independent contract cells"),
        ("primary missed breaches", f"{primary['counts']['breach']} true-BREACH paired cases", "PRIMARY_MISSED_BREACH_CASES.json", "local minus merge", primary["counts"]["fn_local"]-primary["counts"]["fn_merge"], "descriptive counts", "two local misses retained"),
        ("synthetic mechanism", "360 realizations, 36 cells, 10 reused seeds/cell", "SYNTHETIC_FACTOR_CONTRASTS.csv", "local minus merge", "cell and factor distributions", "descriptive seed IQR", "shared seeds and fixed regimes"),
        ("temporal available rate", "756 realization/phase/lookback windows", "TEMPORAL_SUMMARY.json; TEMPORAL_STRATA.csv", "local rate vs exact W truth", temporal["engine_status_counts"]["VALUE"], "descriptive count", "overlapping lookbacks; guards are abstentions"),
        ("resource matched storage", "80 eligible arm-vs-classic seed/workload pairs", "RESOURCE_PAIR_TRADEOFFS.csv", "arm minus classic", "per-pair byte differences", "median/IQR over five seeds/workload", "live block criterion; no population ranking"),
        ("controlled local custom", "30 contracts in 3 measured-local realizations", "LOCAL_METHOD_MATRIX.csv", "local minus merge", int(local_left["wrong"])-int(local_right["wrong"]), "descriptive count", "not an external production trace"),
    ]
    csv_out(out / "CLAIM_EVIDENCE_MAP.csv", [dict(zip(("claim","denominator_and_unit","data_reference","contrast_polarity","effect","uncertainty","scope_limitation"),row)) for row in claims])


def rows_csv(path):
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def file_manifest(out):
    paths = sorted([p for p in out.rglob("*") if p.is_file() and p.name not in {
        "HistMergeBench_Phase6_Analysis_Review.zip", "FILE_MANIFEST.json"}])
    paths += sorted((ROOT / "analysis/phase6").glob("*.py"))
    paths += [ROOT / "analysis/phase6/render_svg.swift"]
    paths += [ROOT / "analysis/phase6/README.md"]
    paths = sorted(set(paths), key=lambda p:str(p.relative_to(ROOT)))
    entries = [{"path":str(p.relative_to(ROOT)),"bytes":p.stat().st_size,"sha256":digest(p)} for p in paths]
    json_out(out / "FILE_MANIFEST.json", {"schema":"phase6.file-manifest.v1","files":entries})
    return paths + [out / "FILE_MANIFEST.json"], entries


def package(out):
    paths, entries = file_manifest(out)
    paths.sort(key=lambda p:str(p.relative_to(ROOT)))
    target = out / "HistMergeBench_Phase6_Analysis_Review.zip"
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in paths:
            info = zipfile.ZipInfo(str(path.relative_to(ROOT)), date_time=(2026,1,1,0,0,0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info,path.read_bytes())
    with zipfile.ZipFile(target) as archive:
        if archive.namelist() != [str(p.relative_to(ROOT)) for p in paths]:
            fail("Phase 6 ZIP path list mismatch")
        for item in entries:
            data = archive.read(item["path"])
            if len(data) != item["bytes"] or sha(data) != item["sha256"]:
                fail("Phase 6 ZIP file hash mismatch")
    return {"zip":str(target),"zip_sha256":digest(target),"files_verified":len(entries)}


def analyze(run, out):
    out.mkdir(parents=True, exist_ok=True)
    initial = audit_index(run, out)
    config, config_sha = load_config(CONFIG)
    plan = json.loads((ART / "EXECUTION_PLAN.json").read_bytes())
    ledgers = verify_context(run, config_sha, plan)
    unit_files = {domain:[run / domain / row["path"] for row in ledger["units"]]
                  for domain,ledger in ledgers.items()}
    primary, _ = primary_analysis(unit_files["primary"], out, config)
    synthetic = synthetic_analysis(unit_files["synthetic"], out, config)
    temporal = temporal_analysis(unit_files["temporal"], out, config)
    resource = resource_analysis(unit_files["resource"], run, out, config)
    local = local_analysis(unit_files["secondary"], out, config)
    from analysis.phase6.figures import render
    render(out)
    if sys.platform == "darwin" and shutil.which("swift"):
        environment = dict(os.environ, SWIFT_MODULECACHE_PATH="/private/tmp/hmb-phase6-swift-cache",
                           CLANG_MODULE_CACHE_PATH="/private/tmp/hmb-phase6-clang-cache")
        completed = subprocess.run(["swift", str(ROOT / "analysis/phase6/render_svg.swift"), str(out)],
                                   cwd=ROOT, env=environment, text=True, capture_output=True)
        if completed.returncode or len(list(out.glob("FIGURE_*.png"))) != 6:
            fail("Mac SVG preview rendering failed: " + completed.stderr[-500:])
    make_findings(out, primary, synthetic, temporal, resource, local)
    final = audit_index(run, out)
    if {k: initial[k] for k in ("index_sha256","file_count","bytes")} != {
            k: final[k] for k in ("index_sha256","file_count","bytes")}:
        fail("Phase 5 indexed inputs changed during analysis")
    integrity = {"schema":"phase6.input-integrity.v1", "status":"VERIFIED_BEFORE_AND_AFTER",
                 "run_id":RUN_ID,"freeze_sha256":FREEZE,"config_sha256":config_sha,
                 "phase5_review_zip_sha256":REVIEW_SHA,"phase5_file_index_sha256":initial["index_sha256"],
                 "indexed_files_verified_before":initial["file_count"],
                 "indexed_files_verified_after":final["file_count"],"indexed_bytes":initial["bytes"],
                 "domain_ledger_sha256":{d:digest(run/d/"DOMAIN_LEDGER.json") for d in DOMAINS},
                 "primary_run_manifest_sha256":digest(run/"primary/RUN_MANIFEST.json"),
                 "no_raw_input_access":True,"no_final_seed_or_engine_invocation":True}
    json_out(out / "INPUT_INTEGRITY.json", integrity)
    validation = {"schema":"phase6.validation.v1","status":"COMPLETE",
                  "input_files_verified":initial["file_count"],"units_verified":3217,
                  "planned_case_run_ids":31276,"case_method_rows":547740,
                  "primary_cases":26800,"synthetic_cases":3600,"temporal_windows":756,
                  "resource_runs":90,"controlled_local_cases":30,"bound_violations":0,
                  "primary_effect":primary["effect_local_minus_merge"],
                  "primary_ci95":primary["bootstrap_ci95"],
                  "primary_sign_flip_p":primary["sign_flip_two_sided_p"]}
    json_out(out / "VALIDATION_RESULTS.json", validation)
    (out / "VALIDATION_REPORT.md").write_text(
        "# Phase 6 validation: COMPLETE\n\n"
        "Read-only audit verified every one of the 3,343 indexed Phase 5 files before and after analysis, "
        "the immutable freeze, prior ZIP hashes, all domain ledgers and the 31,276-ID plan. "
        "All 3,217 units are complete. Aggregate case-method ledgers contain 547,740 rows. "
        "Exact rational oracle, nested oracle identity, point decisions, model bounds and resource "
        "count bounds passed containment checks. Frozen primary effect, bootstrap and sign-flip "
        "were independently reproduced within 1e-12. No input, approval or frozen file was modified. "
        "This audit does not reconstruct source raw events or verify unobserved system behavior.\n")
    return validation


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--run-root",type=Path,default=ROOT/"artifacts/phase5_runs"/RUN_ID)
    parser.add_argument("--out",type=Path,default=ROOT/"artifacts/phase6")
    args=parser.parse_args()
    run, out=args.run_root.resolve(), args.out.resolve()
    if run != ROOT/"artifacts/phase5_runs"/RUN_ID or not out.is_relative_to(ROOT/"artifacts/phase6"):
        fail("analysis run/output paths outside authorized scope")
    try:
        validation=analyze(run,out)
        package_info=package(out)
        print(json.dumps({**validation,**package_info},sort_keys=True))
    except Exception as exc:
        out.mkdir(parents=True,exist_ok=True)
        json_out(out/"VALIDATION_RESULTS.json",{"schema":"phase6.validation.v1","status":"BLOCKED",
                 "reason":type(exc).__name__+": "+str(exc)})
        (out/"VALIDATION_REPORT.md").write_text("# Phase 6 validation: BLOCKED\n\n"+type(exc).__name__+": "+str(exc)+"\n")
        raise


if __name__=="__main__":
    main()
