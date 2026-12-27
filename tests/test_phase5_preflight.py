"""Artificial preflight regressions; no study bytes, approval, or final seed."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import URLError

from histmergebench.analysis_fh import paired_scenario_effect
from histmergebench.campaign import (TT_IDS, atomic_unit, contracts, load_config,
                                     validate_unit, download_pinned_reserved)
from histmergebench.model import ValidationError
from histmergebench.temporal_fh import events_for_sample, generated_events, realization, sample_diagnostics
from scripts.phase4fh import execute, acquire_primary_file
from scripts.run_phase5_domains import expected_domains, validate_domain


ROOT = Path(__file__).resolve().parents[1]


class Phase5PreflightTests(unittest.TestCase):
    def test_artificial_fetch_retry_and_schema_failures(self):
        config, _ = load_config(ROOT / "configs/phase4fh/candidate_v1.json")
        attempts = []
        def transient(*_):
            attempts.append(1)
            raise URLError("artificial timeout")
        valid, rejected, failure = acquire_primary_file("012", {"012": {}}, config, transient)
        self.assertEqual((valid, rejected), (None, None))
        self.assertEqual((len(attempts), failure[1]), (3, "TRANSIENT_TRANSPORT_EXHAUSTED"))
        with patch("scripts.phase4fh.parse_pinned_csv", side_effect=ValidationError("artificial schema")):
            _, _, failure = acquire_primary_file("012", {"012": {}}, config, lambda *_: b"generated in memory")
        self.assertEqual(failure[1], "INVALID_INPUT_SCHEMA")
        with patch("scripts.phase4fh.parse_pinned_csv", return_value=((1, 2), ())):
            valid, rejected, failure = acquire_primary_file("012", {"012": {}}, config,
                                                            lambda *_: b"generated in memory")
        self.assertEqual((valid, rejected, failure), ((1, 2), (), None))

    def test_frozen_plan_domain_unit_counts(self):
        plan = json.loads((ROOT / "artifacts/phase4fh/EXECUTION_PLAN.json").read_bytes())
        self.assertEqual({name: len(units) for name, units in expected_domains(plan).items()},
                         {"primary": 2680, "synthetic": 360, "temporal": 84, "resource": 90, "secondary": 3})

    def test_domain_ledger_rejects_missing_cases_and_stray_units(self):
        unit = "syn:2:balanced:smooth_positive:900001"
        expected = {unit: [unit + ":a", unit + ":b"]}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            atomic_unit(root, unit, {"status": "FAILED", "cases": [{"case_id": unit + ":a"}]},
                        "config", "artificial")
            with self.assertRaises(ValidationError):
                validate_domain(root, "synthetic", expected, "config", "artificial")
            (root / "syn__unexpected.json").write_text("{}")
            with self.assertRaises(ValidationError):
                validate_domain(root, "synthetic", expected, "config", "artificial")

    def test_download_checksum_rejection_without_parsing(self):
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, count):
                self.assert_count = count
                return b"artificial-only"
        pinned = {"012": {"size_bytes": 15, "git_blob_sha1": "0" * 40}}
        with self.assertRaises(ValidationError):
            download_pinned_reserved("012", pinned, downloader=lambda *a, **k: Response())

    def test_absent_whole_cluster_sensitivity(self):
        cases = []
        for i in range(100):
            cases.append({"case_id": f"tt:012:c{i // 10:02d}:k{i % 10}", "status": "COMPLETE",
                          "oracle": {"status": "PASS", "compliance": {"numerator": 1, "denominator": 1}},
                          "methods": [{"method_id": side, "point_decision": "PASS"}
                                      for side in ("hetero_custom_local", "hetero_custom_merge")]})
        result = paired_scenario_effect(cases, expected_scenarios=("012", "013"))
        self.assertEqual(result["effect"], 0)
        self.assertEqual(result["expected_scenarios"], 2)
        self.assertEqual((result["sensitivity_lower"], result["sensitivity_upper"]), (-.5, .5))

    def test_artificial_positive_and_negative_paired_contrasts(self):
        base = {"case_id": "tt:012:c00:k0", "status": "COMPLETE",
                "oracle": {"status": "PASS", "compliance": {"numerator": 1, "denominator": 1}}}
        def contrast(local, merge):
            return paired_scenario_effect([{**base, "methods": [
                {"method_id": "hetero_custom_local", "point_decision": local},
                {"method_id": "hetero_custom_merge", "point_decision": merge}]}],
                expected_per_scenario=1, expected_scenarios=("012",))["effect"]
        self.assertEqual(contrast("BREACH", "PASS"), 1)
        self.assertEqual(contrast("PASS", "BREACH"), -1)

    def test_primary_subset_rejected_before_any_fetch(self):
        class Args:
            file_ids = "012"
            approval = None
            run_id = "artificial"
            output = Path("/tmp/never-created-hmb")
            input_root = None
        with patch("scripts.phase4fh.download_pinned_reserved", side_effect=AssertionError("data I/O")):
            with self.assertRaises(ValidationError):
                execute(Args())
        self.assertEqual(len(TT_IDS), 268)

    def test_corrupted_and_incomplete_committed_unit_rejected(self):
        unit = "tt:012:c00"
        payload = {"status": "FAILED", "pinned_file_id": "012", "reason": "ARTIFICIAL",
                   "cases": [{"case_id": f"{unit}:{c.contract_id}", "status": "FAILED"} for c in contracts()]}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            atomic_unit(root, unit, payload, "config", "artificial")
            path = root / "tt__012__c00.json"
            validate_unit(path, "config", unit, "artificial")
            value = json.loads(path.read_bytes())
            value["payload"]["cases"].pop()
            path.write_text(json.dumps(value, sort_keys=True) + "\n")
            with self.assertRaises(ValidationError):
                validate_unit(path, "config", unit, "artificial")

    def test_new_epoch_does_not_duplicate_pretransition_event(self):
        config, _ = load_config(ROOT / "configs/phase4fh/candidate_v1.json")
        plan = realization(config, "new_label_duplicate", 930001, 2)
        events = generated_events(config, "new_label_duplicate", 930001, 2)
        new = next(s for s in plan["sample_schedule"] if s["source_id"] == "s00" and
                   s["label_epoch"] == "duplicate_new" and s["sample_second"] > 210)
        selected = events_for_sample(events, new, "new_label_duplicate", config)
        self.assertTrue(selected)
        self.assertTrue(all(e.event_seconds >= 210 for e in selected))

    def test_reset_epoch_does_not_observe_lost_event(self):
        config, _ = load_config(ROOT / "configs/phase4fh/candidate_v1.json")
        plan = realization(config, "ordinary_counter_reset", 930001, 2)
        events = generated_events(config, "ordinary_counter_reset", 930001, 2)
        reset = next(s for s in plan["sample_schedule"] if s["source_id"] == "s00" and
                     s["intended_state"] == "reset")
        self.assertFalse(any(e.event_seconds < reset["sample_second"] for e in
                             events_for_sample(events, reset, "ordinary_counter_reset", config)))
        diagnostics = sample_diagnostics(events, plan["sample_schedule"], "ordinary_counter_reset",
                                         config, 150, 270, ("s00", "s01"))
        self.assertIn("observed_cumulative_deltas", diagnostics["s00"])


if __name__ == "__main__":
    unittest.main()
