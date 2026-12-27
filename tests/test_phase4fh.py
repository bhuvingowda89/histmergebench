import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from histmergebench.analysis_fh import (bootstrap_cluster, holm_adjust, paired_scenario_effect, secondary_endpoints,
                                        validate_case)
from histmergebench.campaign import (atomic_unit, authorize_execution, authorized_projection,
    cohort_from_valid, git_blob_sha1, load_config, parse_pinned_csv, planned_cases,
    run_dev, sha, source_allocations, validate_source_manifest, validate_unit,
    open_reserved_after_authorization, download_after_authorization, verify_freeze_manifest)
from histmergebench.model import ValidationError
from histmergebench.resource_fh import block_pair
from histmergebench.resource_fh import final_workload
from histmergebench.remote_write import request_v2
from histmergebench.secondary_service import LocalWorkload
from histmergebench.temporal_fh import realization

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs/phase4fh/candidate_v1.json"
SOURCE = ROOT / "artifacts/phase4fh/SOURCE_MANIFEST.json"


def artificial(case_id, truth, local, merge):
    return {"case_id": case_id, "status": "COMPLETE",
            "oracle": {"status": truth, "compliance": {"numerator": 1 if truth == "PASS" else 0,
                                                    "denominator": 1}},
            "methods": [{"method_id": "hetero_custom_local", "point_decision": local,
                         "lower": None, "upper": None},
                        {"method_id": "hetero_custom_merge", "point_decision": merge,
                         "lower": None, "upper": None}]}


class Phase4FHTests(unittest.TestCase):
    def test_plan_and_allocations(self):
        config, _ = load_config(CONFIG)
        source = json.loads(SOURCE.read_bytes())
        validate_source_manifest(source)
        cases, counts = planned_cases(config, source)
        self.assertEqual(len(cases), 31276)
        self.assertEqual(counts["primary_method_rows_max"], 482400)
        self.assertEqual(counts["temporal_window_lookback_cases"], 756)
        self.assertEqual(source_allocations(32, "95:5"), (380,) + (1,) * 20 + (0,) * 11)
        self.assertEqual(len(set(c["case_id"] for c in cases)), len(cases))
        with tempfile.TemporaryDirectory() as directory:
            altered = json.loads(CONFIG.read_text())
            altered["fixed_method_ids"][0] = "posthoc_method"
            path = Path(directory) / "altered.json"
            path.write_text(json.dumps(altered))
            with self.assertRaises(ValidationError):
                load_config(path)

    def test_synthetic_pinned_csv_parser_and_projection(self):
        config, _ = load_config(CONFIG)
        raw = b"Latency,Other\n100,1\nNaN,2\n-1,3\n,4\n200,5\n"
        pinned = {"name": "012.csv", "size_bytes": len(raw), "git_blob_sha1": git_blob_sha1(raw)}
        valid, rejected = parse_pinned_csv(raw, "012", pinned, config)
        self.assertEqual(valid, ((1, "100"), (5, "200")))
        self.assertEqual([x["ordinal"] for x in rejected], [2, 3, 4])
        self.assertIsNone(cohort_from_valid("012", 0, valid))
        full = tuple((i + 1, "100") for i in range(200))
        scope, rows = cohort_from_valid("012", 0, full)
        projected, p_rows = authorized_projection(scope, rows)
        self.assertEqual((scope.role, projected.role, len(p_rows)), ("reserved", "synthetic", 200))
        self.assertEqual(sum(r.source_id == "B" for r in p_rows), 40)
        self.assertEqual(p_rows[0].observation_id, "012:1")

    def test_atomic_resume_and_config_mismatch(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            payload = {"status": "COMPLETE", "cases": []}
            self.assertEqual(atomic_unit(root, "dev:test", payload, "a" * 64, "run1"), "COMMITTED")
            self.assertEqual(atomic_unit(root, "dev:test", payload, "a" * 64, "run1"), "RESUMED_IDENTICAL")
            path = root / "dev__test.json"
            validate_unit(path, "a" * 64, "dev:test", "run1")
            with self.assertRaises(ValidationError):
                validate_unit(path, "b" * 64, "dev:test", "run1")
            with self.assertRaises(ValidationError):
                atomic_unit(root, "dev:test", {"status": "FAILED"}, "a" * 64, "run1")

    def test_reserved_guard_rejects_before_raw_open(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "config.json").write_bytes(b"{}")
            manifest = {"schema": "phase4fh.freeze.v1", "files": [
                {"path": "config.json", "bytes": 2, "sha256": sha(b"{}")}]}
            raw = json.dumps(manifest, sort_keys=True).encode()
            (root / "FREEZE_MANIFEST.json").write_bytes(raw)
            approval = root / "approval.json"
            opener = Mock(side_effect=AssertionError("reserved opener called"))
            with self.assertRaises(ValidationError):
                authorize_execution(root, root / "FREEZE_MANIFEST.json", sha(raw), None, ("012",), "run1", opener)
            with self.assertRaises(ValidationError):
                open_reserved_after_authorization(root, root / "FREEZE_MANIFEST.json", sha(raw),
                                                  None, ("012",), "012", "run1", root, {}, opener)
            downloader = Mock(side_effect=AssertionError("reserved downloader called"))
            with self.assertRaises(ValidationError):
                download_after_authorization(root, root / "FREEZE_MANIFEST.json", sha(raw),
                                             None, ("012",), "012", "run1", {}, downloader)
            approval.write_text(json.dumps({"schema": "phase5.execution-approval.v1", "freeze_sha256": "bad",
                                            "run_id": "run1", "dataset_ids": ["012"]}))
            with self.assertRaises(ValidationError):
                authorize_execution(root, root / "FREEZE_MANIFEST.json", sha(raw), approval, ("012",), "run1", opener)
            approval.write_text(json.dumps({"schema": "phase5.execution-approval.v1", "freeze_sha256": sha(raw),
                                            "run_id": "run1", "dataset_ids": ["012"]}))
            with self.assertRaises(ValidationError):
                authorize_execution(root, root / "FREEZE_MANIFEST.json", sha(raw), approval, ("013",), "run1", opener)
            with self.assertRaises(ValidationError):
                authorize_execution(root, root / "FREEZE_MANIFEST.json", sha(raw), approval, ("012", "012"), "run1", opener)
            (root / "config.json").write_bytes(b"[]")
            with self.assertRaises(ValidationError):
                verify_freeze_manifest(root, root / "FREEZE_MANIFEST.json", sha(raw))
            (root / "config.json").write_bytes(b"{}")
            with self.assertRaises(ValidationError):
                verify_freeze_manifest(root, root / "FREEZE_MANIFEST.json", "0" * 64)
            alias = root / "alias.json"
            alias.symlink_to(root / "FREEZE_MANIFEST.json")
            with self.assertRaises(ValidationError):
                verify_freeze_manifest(root, alias, sha(raw))
            opener.assert_not_called()
            downloader.assert_not_called()

    def test_analysis_polarity_missing_undefined_and_bootstrap(self):
        cases = [artificial("tt:001:c0:t100", "PASS", "PASS", "BREACH"),
                 artificial("tt:001:c0:t150", "BREACH", "PASS", "BREACH"),
                 artificial("tt:002:c0:t100", "PASS", "PASS", "PASS"),
                 {"case_id": "tt:002:c0:t150", "status": "UNAVAILABLE"}]
        result = paired_scenario_effect(cases, expected_per_scenario=2)
        self.assertEqual(result["scenario_rows"][0]["effect"], 0)
        self.assertEqual(result["scenario_rows"][1]["both_decided"], 1)
        self.assertEqual(result["effect"], 0)
        self.assertEqual(result["scenario_rows"][1]["missing_sensitivity_lower"], -.5)
        b1 = bootstrap_cluster([-.1, 0, .1], draws=100, seed=42)
        self.assertEqual(b1, bootstrap_cluster([-.1, 0, .1], draws=100, seed=42))
        self.assertEqual(holm_adjust([.04, .01, .03]), [.06, .03, .06])
        with self.assertRaises(ValidationError):
            paired_scenario_effect(cases + [cases[0]], expected_per_scenario=3)
        bad = artificial("tt:003:c0:t100", "PASS", "PASS", "PASS")
        bad["methods"][0]["lower"] = {"numerator": 0, "denominator": 1}
        bad["methods"][0]["upper"] = {"numerator": 0, "denominator": 1}
        with self.assertRaises(ValidationError):
            validate_case(bad)
        all_pass = secondary_endpoints([artificial("tt:004:c0:t100", "PASS", "PASS", "BREACH")])
        row = all_pass["scenario_rows"][0]
        self.assertEqual(row["paired_pass"], 1)
        self.assertEqual(row["false_breach_merge_rate"], 1)
        self.assertIsNone(row["missed_breach_local_rate"])
        all_breach = secondary_endpoints([artificial("tt:005:c0:t100", "BREACH", "PASS", "BREACH")])
        self.assertIsNone(all_breach["scenario_rows"][0]["false_breach_local_rate"])

    def test_temporal_lookbacks_and_resource_pair_guard(self):
        config, _ = load_config(CONFIG)
        result = realization(config, "new_label_duplicate", 930001, 2)
        self.assertEqual(len(result["windows"]), 9)
        self.assertTrue(any(s["intended_state"] == "duplicate_event_coverage" for s in result["sample_schedule"]))
        self.assertTrue(any(w["telemetry_event_coverage"]["reason"] == "DUPLICATE_COVERAGE"
                            for w in result["windows"]))
        self.assertTrue(all(w["telemetry_event_coverage"]["reason"] == "COMPLETE"
                            for w in result["windows"] if w["phase"] == "pre"))
        self.assertEqual({w["lookback_seconds"] for w in result["windows"]}, {60, 120, 180})
        run = {"status": "PASS", "seed": 1, "input_sha256": "x", "base_timestamp_ms": 0,
               "source_count": 2, "frames": 4, "spacing_ms": 1000,
               "live_tsdb_before_snapshot": {"blocks": [{"min_time_ms": 0, "max_time_ms": 2000,
                                                           "num_samples": 10}], "block_bytes": 50}}
        other = json.loads(json.dumps(run))
        other["live_tsdb_before_snapshot"]["blocks"][0]["max_time_ms"] = 1000
        self.assertFalse(block_pair(run, other)["eligible"])
        self.assertTrue(block_pair(run, run)["eligible"])

    def test_local_service_executes_real_cpu_sqlite(self):
        with tempfile.TemporaryDirectory() as directory:
            service = LocalWorkload(Path(directory) / "db.sqlite")
            result = service.request("dev-only-1", "cpu_sqlite_read")
            self.assertGreater(result["server_elapsed_ns"], 0)
            self.assertEqual(result["request_id"], "dev-only-1")

    def test_final_synthetic_resource_streams_and_temporal_encodings(self):
        from scripts.run_phase4fh_temporal import encoded_realization
        config, _ = load_config(CONFIG)
        for mode in ("smooth", "near_threshold_mixed"):
            scope, frames, digest = final_workload(940001, mode)
            self.assertEqual(len(frames), 24)
            self.assertEqual(sum(len(rows) for rows in frames[-1].values()), 24576)
            self.assertEqual(digest, final_workload(940001, mode)[2])
        for scenario in config["temporal"]["scenario_types"]:
            plan = realization(config, scenario, 930001, 2)
            series, _ = encoded_realization(config, plan, 1700000000000)
            self.assertTrue(request_v2(series))


if __name__ == "__main__":
    unittest.main()
