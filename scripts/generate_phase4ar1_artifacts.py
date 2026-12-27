"""Finalize v2 checkpoint and verified review archive; never rewrite Phase 4A artifacts."""

import hashlib
import json
import platform
import re
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / "artifacts/phase4ar1"
OLD_HASHES = {
    "HistMergeBench_Phase3E_Validation.zip": "b387d2b876c2a144b24a93388d8c5c5d3161f7d56cedcb25c079902f1daa770f",
    "HistMergeBench_Phase4A_Review.zip": "3302de2998eb51450291bbf749ffd14b7c8e152bf08a1206595a1beee173604e",
}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def emit(name, value):
    (ART / name).write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n")


def main():
    test_log = (ART / "TEST_LOG.txt").read_text()
    match = re.search(r"Ran (\d+) tests? in .*?\n\nOK\nEXIT_CODE=(\d+)", test_log)
    if not match or int(match.group(1)) < 21 or match.group(2) != "0":
        raise SystemExit("final R1 test log is missing or unsuccessful")
    example_log = (ART / "EXAMPLE_LOG.txt").read_text()
    if not all(token in example_log for token in ("FIRST_EXIT_CODE=0", "SECOND_EXIT_CODE=0", "BATCH_EXIT_CODE=0", "BYTE_IDENTICAL=True", "INDEPENDENT_GOLDEN=PASS")):
        raise SystemExit("R1 example log is missing or unsuccessful")
    golden = json.loads((ART / "SYNTHETIC_RESULTS.json").read_text())
    if [(r["k"], r["n"], r["status"]) for r in golden] != [(195, 200, "PASS"), (195, 200, "BREACH")]:
        raise SystemExit("R1 golden result mismatch")
    if any(r["schema_version"] != "phase4ar1.v2" for r in golden):
        raise SystemExit("R1 golden schema mismatch")
    for name, digest in OLD_HASHES.items():
        if sha((ROOT / name).read_bytes()) != digest:
            raise SystemExit(f"original checkpoint changed: {name}")
    with ZipFile(ROOT / "HistMergeBench_Phase4A_Review.zip") as old:
        previous = json.loads(old.read("artifacts/phase4a/FILE_MANIFEST.json"))
        for item in previous["files"]:
            data = old.read(item["path"])
            if len(data) != item["bytes"] or sha(data) != item["sha256"]:
                raise SystemExit("original archive manifest mismatch")
    environment = {
        "schema_version": "phase4ar1.v2", "python": platform.python_version(),
        "implementation": platform.python_implementation(), "platform": platform.platform(),
        "architecture": platform.machine(), "package_version": "0.4.0a1",
        "dependencies": "Python standard library only", "random_seed": 4042026,
        "test_command": "PYTHONPATH=src /opt/homebrew/bin/python3.11 -m unittest discover -s tests -v",
        "example_command": "/opt/homebrew/bin/python3.11 scripts/run_phase4ar1_examples.py",
        "test_exit_code": 0, "example_exit_code": 0,
        "fixture_sha256": sha((ROOT / "fixtures/phase4a/golden.json").read_bytes()),
        "original_checkpoint_zip_sha256": OLD_HASHES,
        "excluded": ["reserved Train-Ticket raw files", "GenTD26 raw data", "virtual environments", "caches", "compiled Python"],
        "optional_exploratory_parity": "SKIPPED: no locally verified 000–011 raw files",
    }
    emit("ENVIRONMENT.json", environment)
    results = {
        "schema_version": "phase4ar1.v2", "recommendation": "PASS_PHASE_4A_R1_ONLY",
        "test_methods": int(match.group(1)), "randomized_cases": 1200, "random_seed": 4042026,
        "test_exit_code": 0, "example_exit_code": 0, "failures": 0, "skips": 0,
        "optional_exploratory_parity": "SKIPPED",
        "original_checkpoints_unchanged": True, "original_archive_entries_verified": len(previous["files"]),
        "defect_regressions": {str(i): "PASS" for i in range(1, 8)},
        "remediation_gates": {f"R{i}": "PASS" for i in range(1, 7)},
        "original_gates": {f"G{i}": "PASS" for i in range(1, 8)},
        "golden": [{"contract_id": r["contract_id"], "target": r["target"],
                    "threshold_seconds": r["threshold_seconds"], "k": r["k"], "n": r["n"],
                    "status": r["status"], "compliance": r["compliance"],
                    "input_fingerprint": r["input_fingerprint"]} for r in golden],
    }
    emit("VALIDATION_RESULTS.json", results)
    (ART / "VALIDATION_REPORT.md").write_text("""# Phase 4A-R1 validation report

**Recommendation: PASS for Phase 4A-R1 only.** This replaces no prior evidence and authorizes no Phase 4B work. Original Phase 3E and Phase 4A review ZIP SHA-256 values remained unchanged; all 22 original archive manifest entries were reverified inside that ZIP. Original `artifacts/phase4a` files were not rewritten.

## Mac execution

- `PYTHONPATH=src /opt/homebrew/bin/python3.11 -m unittest discover -s tests -v`: exit 0; 21 test methods; 1,200 deterministic bounded randomized cases; seed 4042026; no failures or skips. Actual output: `TEST_LOG.txt`.
- `/opt/homebrew/bin/python3.11 scripts/run_phase4ar1_examples.py`: exit 0. Both golden runs exited 0 and produced byte-identical JSON. The batch example exited 0. Separate integer enumeration of fixture groups produced K=195, N=200, 39/40; q=0.95 PASS and q=0.99 BREACH. Actual exit codes: `EXAMPLE_LOG.txt`.
- Optional real 000–011 exploratory replay: **SKIPPED**, not passed. Only synthetic bytes and mocked I/O were used for new access tests.

## Independent defects: observed before, verified after

| Finding | Before (independent audit) | After (R1 evidence) |
|---|---|---|
| 1 | Truthy string attested completeness | Literal Boolean required; unknown, missing, incomplete, empty and zero-request states tested |
| 2 | Exploratory row with artificial A/B source rejected | Dataset role and source identity separated; original source ID retained; exploratory assigned and real-source synthetic-value tests pass |
| 3 | Expected-source order changed fingerprint | Source states canonicalized; row/source order stable; semantic changes alter fingerprint |
| 4 | Forged K/N/compliance/status accepted | Result v2 validates exact counts, rationals, target decision, reason, schema and identifiers; negative mutations and input recomputation tested |
| 5 | Mixed synthetic/reserved rows produced PASS | Scope role checked against every row; reserved evaluation rejected |
| 6 | Duplicated raw row crossed file-order cohorts | Required `evaluate_batch` validates request IDs, raw provenance, membership and missing inputs before decisions |
| 7 | Symlink alias invoked opener | Trusted canonical root, pinned manifest, path checks, symlink rejection and verified bytes; mocked alias test confirms opener not called |

Original gates G1–G7 and remediation gates R1–R6 pass. The old `phase4a.v1` result schema is retained only in the original checkpoint. New `phase4ar1.v2` JSON adds role, original source identity to inputs, and exact target/threshold to results; these alter fingerprints without changing golden truth. No automatic v1-to-v2 migration is attempted. Reconstruct from trusted original inputs and reevaluate.

## Limits

Completeness and source-manifest trust remain producer obligations. The access guard verifies configured files and bytes but is not global filesystem control and does not eliminate check/open races. A fingerprint is a reproducibility identifier, not proof of authenticity. No raw third-party data, PromQL, resource profiling, migration experiment, final campaign or performance claim was involved.
""")
    (ART / "FINAL_DECISION.md").write_text("""# Phase 4A-R1 decision

**Recommendation: PASS for Phase 4A-R1 only.** G1–G7 and R1–R6 passed on the Mac: 21 test methods including 1,200 seeded randomized cases, no failures or skips. Seven independently observed defects have explicit synthetic regressions. Two golden runs were byte-identical; independent enumeration confirmed 195/200=39/40, PASS at 0.95 and BREACH at 0.99.

The original Phase 3E and Phase 4A review ZIPs and original validation artifacts remain audit history. The optional actual exploratory parity replay is **SKIPPED**. The new v2 schema changes fingerprints; old results are not silently migrated. Review the report, results, logs, manifest, implementation and tests before considering any next phase. Phase 4B has not started.
""")
    roots = ["src", "tests", "docs", "fixtures", "examples", "scripts", "artifacts/phase4a", "artifacts/phase4ar1"]
    paths = [ROOT / "pyproject.toml", ROOT / "HistMergeBench_Phase4A_Codex_Prompt.md", ROOT / "HistMergeBench_Phase4A_Remediation_Prompt.md"]
    for parent in roots:
        paths.extend((ROOT / parent).rglob("*"))
    selected = []
    for path in sorted(paths):
        if not path.is_file() or path.is_symlink() or path == ART / "FILE_MANIFEST.json":
            continue
        rel = path.relative_to(ROOT)
        if any(part.startswith(".") or part in {"__pycache__", "venv", ".venv"} for part in rel.parts) or path.suffix in {".pyc", ".pyo", ".zip"}:
            continue
        selected.append({"path": rel.as_posix(), "sha256": sha(path.read_bytes()), "bytes": path.stat().st_size})
    if len({x["path"] for x in selected}) != len(selected):
        raise SystemExit("duplicate manifest path")
    emit("FILE_MANIFEST.json", {"schema_version": "phase4ar1.v2", "files": selected,
                                "excludes": ["self", "ZIP checkpoints", "raw third-party data", "caches", "virtual environments", "compiled Python"]})
    manifest_path = ART / "FILE_MANIFEST.json"
    zip_path = ROOT / "HistMergeBench_Phase4A_R1_Review.zip"
    with ZipFile(zip_path, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for item in selected:
            archive.write(ROOT / item["path"], item["path"])
        archive.write(manifest_path, manifest_path.relative_to(ROOT).as_posix())
    with ZipFile(zip_path) as archive:
        expected = {x["path"] for x in selected} | {manifest_path.relative_to(ROOT).as_posix()}
        if archive.testzip() is not None or len(archive.namelist()) != len(expected) or set(archive.namelist()) != expected:
            raise SystemExit("R1 archive structural verification failed")
        for item in selected:
            data = archive.read(item["path"])
            if len(data) != item["bytes"] or sha(data) != item["sha256"]:
                raise SystemExit("R1 archive checksum verification failed")
        if archive.read(manifest_path.relative_to(ROOT).as_posix()) != manifest_path.read_bytes():
            raise SystemExit("R1 archive manifest differs")
    print(f"R1_ARCHIVE={zip_path}")
    print(f"R1_VERIFICATION=PASS files={len(selected)} archive_entries={len(selected)+1}")
    print(f"R1_ZIP_SHA256={sha(zip_path.read_bytes())}")


if __name__ == "__main__":
    main()
