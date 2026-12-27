"""Run reproducible synthetic examples and retain real exit codes and byte comparison."""

import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / "artifacts/phase4ar1"
ENV = {**os.environ, "PYTHONPATH": "src"}


def run(path):
    return subprocess.run([sys.executable, path], cwd=ROOT, env=ENV, capture_output=True)


def main():
    first = run("examples/synthetic_e2e.py")
    second = run("examples/synthetic_e2e.py")
    batch = run("examples/synthetic_batch.py")
    fixture = json.loads((ROOT / "fixtures/phase4a/golden.json").read_text())
    n = sum(g["count"] for g in fixture["groups"])
    k = sum(g["count"] for g in fixture["groups"] if int(g["latency_text"]) <= 300)
    independent = (k, n, k * 100 >= n * 95, k * 100 >= n * 99) == (195, 200, True, False)
    identical = first.stdout == second.stdout
    log = (f"FIRST_EXIT_CODE={first.returncode}\nSECOND_EXIT_CODE={second.returncode}\n"
           f"BATCH_EXIT_CODE={batch.returncode}\nBYTE_IDENTICAL={identical}\n"
           f"INDEPENDENT_GOLDEN={'PASS' if independent else 'FAIL'} K={k} N={n} "
           f"RATIO=39/40 q95=PASS q99=BREACH\n"
           f"BATCH_OUTPUT={batch.stdout.decode('utf-8', errors='replace').strip()}\n")
    (ART / "EXAMPLE_LOG.txt").write_text(log)
    if any(r.returncode != 0 for r in (first, second, batch)) or not identical or not independent:
        raise SystemExit("synthetic example validation failed; see EXAMPLE_LOG.txt")
    (ART / "SYNTHETIC_RESULTS.json").write_bytes(first.stdout)
    print(log, end="")


if __name__ == "__main__":
    main()
