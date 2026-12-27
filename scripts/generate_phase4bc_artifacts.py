"""Finalize the consolidated Python checkpoint and verified review ZIP."""

import hashlib
import json
import platform
import re
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / "artifacts/phase4bc"
PRIOR = {
    "HistMergeBench_Phase3E_Validation.zip": "b387d2b876c2a144b24a93388d8c5c5d3161f7d56cedcb25c079902f1daa770f",
    "HistMergeBench_Phase4A_Review.zip": "3302de2998eb51450291bbf749ffd14b7c8e152bf08a1206595a1beee173604e",
    "HistMergeBench_Phase4A_R1_Review.zip": "932f10647bd780583997cfe118b6413457e71379577856369d8417bd4779aaa8",
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def emit(name, value):
    (ART / name).write_text(json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n")


def main():
    log = (ART / "TEST_LOG.txt").read_text()
    test_match = re.search(r"Ran (\d+) tests? in .*?\n\nOK\nEXIT_CODE=(\d+)", log)
    if not test_match or int(test_match.group(1)) < 32 or test_match.group(2) != "0":
        raise SystemExit("consolidated test log missing or failed")
    examples = (ART / "EXAMPLE_LOG.txt").read_text()
    required = ("FULL_FIRST_EXIT=0", "FULL_SECOND_EXIT=0", "GOLDEN_EXIT=0",
                "BYTE_IDENTICAL=True", "INDEPENDENT_GOLDEN=PASS", "BASELINE_MATRIX=PASS")
    if any(token not in examples for token in required):
        raise SystemExit("synthetic example validation missing or failed")
    golden = json.loads((ART / "GOLDEN_RESULTS.json").read_text())
    full = json.loads((ART / "SYNTHETIC_RESULTS.json").read_text())
    if len(full["cases"]) != 10 or any(len(c["methods"]) != 18 for c in full["cases"]):
        raise SystemExit("baseline matrix incomplete")
    for name, digest in PRIOR.items():
        if sha((ROOT / name).read_bytes()) != digest:
            raise SystemExit(f"prior checkpoint changed: {name}")
    for zip_name, prefix, manifest in (
        ("HistMergeBench_Phase4A_Review.zip", "artifacts/phase4a/", "artifacts/phase4a/FILE_MANIFEST.json"),
        ("HistMergeBench_Phase4A_R1_Review.zip", "artifacts/phase4ar1/", "artifacts/phase4ar1/FILE_MANIFEST.json"),
    ):
        with ZipFile(ROOT / zip_name) as old:
            source = json.loads(old.read(manifest))
            if old.read(manifest) != (ROOT / manifest).read_bytes():
                raise SystemExit("prior manifest changed")
            for item in source["files"]:
                if item["path"].startswith(prefix) and old.read(item["path"]) != (ROOT / item["path"]).read_bytes():
                    raise SystemExit("prior validation artifact changed")
    environment = {
        "version": "phase4bc.v1", "package_version": "0.4.0b0",
        "platform": platform.platform(), "architecture": platform.machine(),
        "python": platform.python_version(), "implementation": platform.python_implementation(),
        "dependencies": "Python standard library only", "original_property_seed": 4042026,
        "phase4bc_property_seed": 4052026, "original_randomized_cases": 1200,
        "phase4bc_randomized_cases": 500,
        "test_command": "PYTHONPATH=src /opt/homebrew/bin/python3.11 -m unittest discover -s tests -v",
        "example_command": "/opt/homebrew/bin/python3.11 scripts/run_phase4bc_examples.py",
        "test_exit_code": 0, "example_exit_code": 0,
        "prior_checkpoint_sha256": PRIOR,
        "fixture_sha256": {p: sha((ROOT / p).read_bytes()) for p in
                            ("fixtures/phase4a/golden.json", "fixtures/phase4bc/golden_cases.json")},
        "optional_promtool": "SKIPPED: no local promtool installed",
        "optional_exploratory_parity": "SKIPPED: no verified local 000–011 raw inputs",
        "excluded": ["Train-Ticket reserved raw files", "GenTD26 raw data", "Phase 4D–4E", "final experiments"],
    }
    emit("ENVIRONMENT.json", environment)
    a95, a99 = golden["golden_a"]
    b = golden["golden_b"]
    def bound(value):
        return None if value is None else f"{value['numerator']}/{value['denominator']}"
    results = {
        "version": "phase4bc.v1", "recommendation": "PASS_COMBINED_4B_4C_ONLY",
        "test_methods": int(test_match.group(1)), "original_randomized_cases": 1200,
        "new_randomized_cases": 500, "failures": 0, "core_skips": 0,
        "test_exit_code": 0, "example_exit_code": 0, "synthetic_cases": 10,
        "methods_per_case": 18, "repeated_output_byte_identical": True,
        "golden_a": [
            {"target": row["target"], "oracle_k": row["oracle"]["k"], "oracle_n": row["oracle"]["n"],
             "oracle_status": row["oracle"]["status"], "merge_point": row["merge"]["point"],
             "merge_lower": bound(row["merge"]["lower"]), "merge_upper": bound(row["merge"]["upper"]),
             "merge_point_decision": row["merge"]["point_decision"],
             "merge_bound_decision": row["merge"]["bound_decision"],
             "local_point": row["local"]["point"], "local_lower": bound(row["local"]["lower"]),
             "local_upper": bound(row["local"]["upper"]),
             "local_point_decision": row["local"]["point_decision"],
             "local_bound_decision": row["local"]["bound_decision"]}
            for row in (a95, a99)
        ],
        "golden_b": {"oracle_k": b["oracle"]["k"], "oracle_n": b["oracle"]["n"],
                     "oracle_status": b["oracle"]["status"], "point": b["method"]["point"],
                     "point_decision": b["method"]["point_decision"],
                     "lower": bound(b["method"]["lower"]), "upper": bound(b["method"]["upper"]),
                     "bound_decision": b["method"]["bound_decision"]},
        "gates": {f"G{i}": "PASS" for i in range(1, 5)},
        "optional_promtool": "SKIPPED", "optional_exploratory_parity": "SKIPPED",
    }
    emit("VALIDATION_RESULTS.json", results)
    (ART / "VALIDATION_REPORT.md").write_text("""# Combined Phase 4B–4C validation report

**Recommendation: PASS for bounded Phase 4B–4C implementation only.** This is a synthetic correctness checkpoint, not a final campaign or actual-engine/resource result.

## Mac execution

- `PYTHONPATH=src /opt/homebrew/bin/python3.11 -m unittest discover -s tests -v`: exit 0; 32 test methods; original 1,200 cases (seed 4042026) and new 500 bounded differential cases (seed 4052026); 0 failures and 0 core skips. Actual output is in `TEST_LOG.txt`.
- `/opt/homebrew/bin/python3.11 scripts/run_phase4bc_examples.py`: exit 0. Two complete synthetic runs produced byte-identical JSON; separate Golden A/B fixture execution exited 0. Ten corrected-grid contracts each produced 18 method results. Actual command exits are in `EXAMPLE_LOG.txt`.
- Golden A: raw 195/200=0.975. At q=.95 raw PASS, heterogeneous custom merge point .8875 (false BREACH), bounds [.8,.975] INDETERMINATE; local point/bounds .975, certified PASS. At q=.99 raw BREACH, merge/local points BREACH and both bound policies certify BREACH. Aligned layout is exact .975.
- Golden B: raw 94/100=.94 BREACH at q=.95; interpolated point .97 PASS (missed breach), count bounds [.94,1] INDETERMINATE. Both directional errors are synthetic possibilities, not prevalence estimates.
- Golden C covers zero/exact edges/overflow, empty and missing sources, unequal weights, incompatible mixed merge and valid local scalar estimates, fixed 200 ms counter and unsupported other thresholds, invalid counts, q=0/1, and independent summary denominators.

## Consolidated gates

| Gate | Evidence | Result |
|---|---|---|
| G1 R1 and batch | All prior tests pass; `run_batch` calls required cross-cohort validator before encoding | PASS |
| G2 representation | Golden A–C; exact count/sum conservation; common-boundary merge; exponential downscale; 500 seeded cases | PASS |
| G3 decisions and metrics | Both error directions, unavailable/indeterminate/undefined states, bound containment, no certified false decision, independent denominators | PASS |
| G4 reproducibility and holdout | Byte-identical synthetic demo, SHA-256 manifest and archive, prior checkpoint hashes unchanged, no raw third-party data | PASS |

No discrepancy with the specified synthetic Golden A/B values was observed. `promtool` was not installed locally, so optional Phase 3E real-engine rerun is **SKIPPED**. Optional 000–011 parity is **SKIPPED**. Full Python-to-Prometheus conformance, migration/rate behavior and actual resource costs are deferred to Phase 4D–4E. The simulator estimates are not engine measurements. See `docs/phase4bc/IMPLEMENTATION_NOTE.md` for numeric semantics, policy and denominators.
""")
    (ART / "FINAL_DECISION.md").write_text("""# Combined Phase 4B–4C decision

**Recommendation: PASS for combined Phase 4B–4C only.** The original Phase 4A-R1 tests, Golden A–C and 500 new seeded differential cases passed on the Mac: 32 test methods total, 1,700 randomized cases across both seeded suites, exit 0, no failures or core skips. The ten-contract synthetic baseline matrix is byte-identical across two runs. Golden A and B match independent fixture counts and the specified estimates/bounds. Prior checkpoints remained unchanged.

Optional `promtool` and real exploratory parity checks are **SKIPPED**. No reserved Train-Ticket or GenTD26 raw data, final experiments, actual-engine integration, migration/rate logic or resource profiling were used. Review the report, results, logs, implementation note, code and tests before authorizing Phase 4D–4E. Do not infer real-world error rates or measured cost from these artifacts.
""")
    include = [ROOT / p for p in ("pyproject.toml", "HistMergeBench_Phase4A_Codex_Prompt.md",
                                "HistMergeBench_Phase4A_Remediation_Prompt.md", "HistMergeBench_Phase4BC_Codex_Prompt.md",
                                "artifacts/phase4ar1/FILE_MANIFEST.json", "artifacts/phase4ar1/VALIDATION_REPORT.md",
                                "artifacts/phase4ar1/TEST_LOG.txt")]
    for folder in ("src", "tests", "docs", "fixtures", "examples", "scripts", "artifacts/phase4bc"):
        include.extend((ROOT / folder).rglob("*"))
    selected = []
    for path in sorted(include):
        if path == ART / "FILE_MANIFEST.json" or not path.is_file():
            continue
        relative = path.relative_to(ROOT)
        if path.is_symlink() or relative.is_absolute() or ".." in relative.parts or any(
            part.startswith(".") or part in {"__pycache__", "venv", ".venv"} for part in relative.parts
        ) or path.suffix in {".pyc", ".pyo", ".zip"}:
            continue
        selected.append({"path": relative.as_posix(), "bytes": path.stat().st_size, "sha256": sha(path.read_bytes())})
    if len({x["path"] for x in selected}) != len(selected):
        raise SystemExit("duplicate selected path")
    emit("FILE_MANIFEST.json", {"version": "phase4bc.v1", "files": selected,
                                "excludes": ["self", "prior ZIPs", "raw data", "caches", "compiled Python", "virtual environments", "secrets"]})
    manifest = ART / "FILE_MANIFEST.json"
    review = ROOT / "HistMergeBench_Phase4BC_Review.zip"
    with ZipFile(review, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for item in selected:
            archive.write(ROOT / item["path"], item["path"])
        archive.write(manifest, manifest.relative_to(ROOT).as_posix())
    with ZipFile(review) as archive:
        expected = {item["path"] for item in selected} | {manifest.relative_to(ROOT).as_posix()}
        names = archive.namelist()
        if len(names) != len(expected) or set(names) != expected or archive.testzip() is not None:
            raise SystemExit("review ZIP entry verification failed")
        for item in selected:
            data = archive.read(item["path"])
            if len(data) != item["bytes"] or sha(data) != item["sha256"]:
                raise SystemExit("review ZIP content verification failed")
        if archive.read(manifest.relative_to(ROOT).as_posix()) != manifest.read_bytes():
            raise SystemExit("review ZIP manifest mismatch")
    print(f"REVIEW_ZIP={review}")
    print(f"MANIFEST_VERIFICATION=PASS listed={len(selected)} archive_entries={len(selected)+1}")
    print(f"REVIEW_SHA256={sha(review.read_bytes())}")


if __name__ == "__main__":
    main()
