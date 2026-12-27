"""Capture actual synthetic demo exit codes and compare independent fixture expectations."""

import json
import os
from fractions import Fraction
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / "artifacts/phase4bc"
ENV = {**os.environ, "PYTHONPATH": "src"}


def execute(path):
    return subprocess.run([sys.executable, path], cwd=ROOT, env=ENV, capture_output=True)


def main():
    first = execute("examples/synthetic_phase4bc.py")
    second = execute("examples/synthetic_phase4bc.py")
    golden_run = execute("examples/golden_phase4bc.py")
    if any(r.returncode != 0 for r in (first, second, golden_run)):
        (ART / "EXAMPLE_LOG.txt").write_text(
            f"FULL_FIRST_EXIT={first.returncode}\nFULL_SECOND_EXIT={second.returncode}\nGOLDEN_EXIT={golden_run.returncode}\n")
        raise SystemExit("synthetic example failed")
    identical = first.stdout == second.stdout
    full = json.loads(first.stdout)
    golden = json.loads(golden_run.stdout)
    fixture = json.loads((ROOT / "fixtures/phase4bc/golden_cases.json").read_text())
    a = fixture["golden_a"]
    b = fixture["golden_b"]
    a_n = sum(g[2] for g in a["groups"])
    a_k = sum(g[2] for g in a["groups"] if Fraction(g[1]) <= Fraction(a["threshold_seconds"]))
    b_n = sum(g[2] for g in b["groups"])
    b_k = sum(g[2] for g in b["groups"] if Fraction(g[1]) <= Fraction(b["threshold_seconds"]))
    expected = a["hand_expected"]
    golden_ok = (a_k, a_n, b_k, b_n) == (195, 200, 94, 100)
    for entry in golden["golden_a"]:
        golden_ok &= (entry["oracle"]["k"], entry["oracle"]["n"]) == (a_k, a_n)
        golden_ok &= abs(entry["merge"]["point"] - float(Fraction(expected["merge_point"]))) < 1e-12
        golden_ok &= abs(entry["local"]["point"] - float(Fraction(expected["local_point"]))) < 1e-12
        golden_ok &= (entry["oracle"]["status"] == ("PASS" if Fraction(a_k, a_n) >= Fraction(entry["target"]) else "BREACH"))
    observed_b = golden["golden_b"]
    golden_ok &= (observed_b["oracle"]["k"], observed_b["oracle"]["n"], observed_b["oracle"]["status"]) == (94, 100, "BREACH")
    golden_ok &= (observed_b["method"]["point"], observed_b["method"]["point_decision"], observed_b["method"]["bound_decision"]) == (.97, "PASS", "INDETERMINATE")
    matrix_ok = len(full["cases"]) == 10 and all(len(c["methods"]) == 18 for c in full["cases"])
    log = (f"FULL_FIRST_EXIT={first.returncode}\nFULL_SECOND_EXIT={second.returncode}\n"
           f"GOLDEN_EXIT={golden_run.returncode}\nBYTE_IDENTICAL={identical}\n"
           f"INDEPENDENT_GOLDEN={'PASS' if golden_ok else 'FAIL'} A={a_k}/{a_n} B={b_k}/{b_n}\n"
           f"BASELINE_MATRIX={'PASS' if matrix_ok else 'FAIL'} cases={len(full['cases'])} methods_per_case=18\n")
    (ART / "EXAMPLE_LOG.txt").write_text(log)
    if not (identical and golden_ok and matrix_ok):
        raise SystemExit("synthetic evidence mismatch")
    (ART / "SYNTHETIC_RESULTS.json").write_bytes(first.stdout)
    (ART / "GOLDEN_RESULTS.json").write_bytes(golden_run.stdout)
    print(log, end="")


if __name__ == "__main__":
    main()
