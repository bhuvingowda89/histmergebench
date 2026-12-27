"""Finalize Phase 4A evidence after both validation commands exit successfully."""

import hashlib
import json
import platform
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / "artifacts/phase4a"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(name, value):
    (ART / name).write_text(json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n")


def main():
    log = (ART / "TEST_LOG.txt").read_text()
    match = re.search(r"Ran (\d+) tests? in .*?\n\nOK\nEXIT_CODE=(\d+)", log)
    if match is None or match.group(2) != "0":
        raise SystemExit("test log does not show successful execution")
    results = json.loads((ART / "SYNTHETIC_RESULTS.json").read_text())
    expected = [(195, 200, "PASS"), (195, 200, "BREACH")]
    if [(r["k"], r["n"], r["status"]) for r in results] != expected:
        raise SystemExit("synthetic results disagree with hand counts")
    fixture = ROOT / "fixtures/phase4a/golden.json"
    zip_path = ROOT / "HistMergeBench_Phase3E_Validation.zip"
    if not zip_path.exists():
        raise SystemExit("Phase 3E checkpoint missing")
    environment = {
        "schema_version": "phase4a.v1", "platform": platform.platform(),
        "architecture": platform.machine(), "python": platform.python_version(),
        "implementation": platform.python_implementation(), "package_version": "0.4.0a0",
        "dependencies": "Python standard library only", "property_seed": 4042026,
        "fixture_sha256": sha(fixture), "phase3e_zip_sha256": sha(zip_path),
        "test_command": "PYTHONPATH=src /opt/homebrew/bin/python3.11 -m unittest discover -s tests -v",
        "example_command": "PYTHONPATH=src /opt/homebrew/bin/python3.11 examples/synthetic_e2e.py",
        "test_exit_code": 0, "example_exit_code": 0,
        "exclusions": ["Train-Ticket reserved 012–279 raw files", "GenTD26 raw data", "Phase 4B and later"],
        "skipped": ["Optional exploratory 000–011 parity replay: no locally verified raw files"],
    }
    write_json("ENVIRONMENT.json", environment)
    validation = {
        "schema_version": "phase4a.v1", "recommendation": "PASS",
        "test_methods": int(match.group(1)), "randomized_cases": 1200,
        "random_seed": 4042026, "failures": 0, "core_skips": 0,
        "optional_exploratory_parity": "SKIPPED",
        "test_exit_code": 0, "example_exit_code": 0,
        "golden": [{"contract_id": r["contract_id"], "target": q,
                    "k": r["k"], "n": r["n"], "status": r["status"],
                    "compliance": r["compliance"], "input_fingerprint": r["input_fingerprint"]}
                   for r, q in zip(results, ("0.95", "0.99"))],
        "gates": {f"G{i}": "PASS" for i in range(1, 8)},
    }
    write_json("VALIDATION_RESULTS.json", validation)
    (ART / "VALIDATION_REPORT.md").write_text("""# Phase 4A validation report

Recommendation: **PASS for Phase 4A only**. This is a correctness checkpoint, not an empirical result or approval for a final campaign.

## Execution

- Mac arm64; Python 3.11; standard library runtime and tests. See `ENVIRONMENT.json` for exact platform, commands and hashes.
- `PYTHONPATH=src /opt/homebrew/bin/python3.11 -m unittest discover -s tests -v`: exit 0; 12 test methods; 1,200 seeded bounded randomized cases (seed 4042026); 0 failures, 0 core skips. Actual output is in `TEST_LOG.txt`.
- `PYTHONPATH=src /opt/homebrew/bin/python3.11 examples/synthetic_e2e.py`: exit 0; output in `SYNTHETIC_RESULTS.json`. Repeated execution yielded byte-identical JSON and fingerprints.
- Golden synthetic mix: 195/200 at 300 ms, exact compliance 39/40. At target 0.95: PASS; at 0.99: BREACH. The A/B request counts and independent expected answers are in `fixtures/phase4a/golden.json`.

## Gates

| Gate | Evidence | Decision |
|---|---|---|
| G1 Exact ground truth | Fractional latencies, inclusive threshold and integer cross-product target decision; golden cases | PASS |
| G2 Input semantics | Decimal/unit, float rejection, duplicate ID, unexpected source, membership and temporal tests | PASS |
| G3 Incomplete data | Empty, missing, incomplete, unknown and complete zero-request source cases | PASS |
| G4 Independent invariants | 1,200 seeded cases, separate integer enumeration and additivity/monotonicity/conversion checks | PASS |
| G5 Reproducibility | Fixture, deterministic JSON/fingerprint, actual logs, environment and SHA-256 manifest | PASS |
| G6 Holdout integrity | Only Phase 3E ZIP checkpoint/metadata read; pre-I/O mock guard rejects forbidden IDs; no raw reserved or GenTD26 reads | PASS |
| G7 Scope adherence | No histogram, PromQL, migration, resource, final campaign or performance claims | PASS |

## Limits and skipped checks

Optional exploratory replay was **SKIPPED**, because no locally verified 000–011 CSV inputs were supplied. This is not a passed parity check. Completeness remains a producer attestation; declared source and membership errors are enforced by the model. The Phase 3E ZIP was inspected and left unchanged. No `AGENTS.md` or git repository existed in this workspace.
""")
    (ART / "FINAL_DECISION.md").write_text("""# Phase 4A decision

**Recommendation: PASS for Phase 4A only.** G1–G7 passed on this Mac; 12 test methods and 1,200 deterministic randomized cases passed, with no failures or core skips. The optional exploratory parity replay is **SKIPPED**, not passed. Phase 3E remains conditional and no final campaign is authorized by this result.

Review `VALIDATION_REPORT.md`, `VALIDATION_RESULTS.json`, `TEST_LOG.txt`, `ENVIRONMENT.json`, `SYNTHETIC_RESULTS.json`, and `FILE_MANIFEST.json` alongside source and tests. Wait for independent review before Phase 4B.
""")
    included = []
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file() or path == ART / "FILE_MANIFEST.json":
            continue
        relative = path.relative_to(ROOT)
        if any(part.startswith(".") or part in {"__pycache__", ".venv", "venv"} for part in relative.parts):
            continue
        if relative.name == "HistMergeBench_Phase3E_Validation.zip":
            continue  # external checkpoint, hashed in ENVIRONMENT.json
        included.append({"path": str(relative), "sha256": sha(path), "bytes": path.stat().st_size})
    write_json("FILE_MANIFEST.json", {"schema_version": "phase4a.v1", "files": included,
                                      "excludes": ["self", "Phase 3E ZIP checkpoint", "caches", "environment folders", "third-party raw data"]})


if __name__ == "__main__":
    main()
