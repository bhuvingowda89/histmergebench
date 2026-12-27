"""Small artificial fixtures for Phase 6 denominator and pairing rules."""

from fractions import Fraction
import unittest

from analysis.phase6.analyze import Metrics, joint_outcome, paired_file_effect, quantile, temporal_pair_cause
from histmergebench.resource_fh import block_pair


class Phase6Fixtures(unittest.TestCase):
    def test_null_class_denominator_and_unsupported_point(self):
        metric = Metrics()
        unsupported = {"point": None, "point_decision": "UNAVAILABLE", "lower": None,
                       "upper": None, "bound_decision": "UNAVAILABLE"}
        metric.add(Fraction(1), "PASS", unsupported, Fraction(95,100))
        row = metric.row()
        self.assertEqual(row["planned"], 1)
        self.assertEqual(row["point_unavailable"], 1)
        self.assertIsNone(row["missed_breach_rate_decided_breach"])
        self.assertIsNone(row["conditional_error"])

    def test_missing_whole_cluster_envelope(self):
        absent = paired_file_effect(0,0,0,100)
        self.assertIsNone(absent["conditional_effect"])
        self.assertEqual((absent["sensitivity_lower"],absent["sensitivity_upper"]),(-1,1))
        present = paired_file_effect(0,0,100,100)
        self.assertEqual((present["conditional_effect"],present["sensitivity_lower"],present["sensitivity_upper"]),(0,0,0))

    def test_paired_file_and_joint_polarity(self):
        self.assertEqual(joint_outcome("PASS","PASS","BREACH"),"local_only_correct")
        self.assertEqual(joint_outcome("PASS","BREACH","PASS"),"merge_only_correct")
        self.assertEqual(joint_outcome("PASS","BREACH","BREACH"),"both_wrong")
        self.assertIsNone(joint_outcome("PASS","UNAVAILABLE","PASS"))
        self.assertEqual(paired_file_effect(2,5,10,10)["conditional_effect"],-.3)
        self.assertEqual(quantile([0,1,2,3],.5),1.5)

    def test_temporal_guard_and_merge_exclusions(self):
        self.assertEqual(temporal_pair_cause("GUARD_COUNTER_RESET","PASS",{"engine":{"status":"VALUE"}}),
                         "LOCAL_GUARD_COUNTER_RESET")
        self.assertEqual(temporal_pair_cause("VALUE","PASS",{"status":"INCOMPATIBLE_MIXED_CLASSIC_NATIVE"}),
                         "INCOMPATIBLE_MIXED_CLASSIC_NATIVE")
        self.assertEqual(temporal_pair_cause("VALUE","PASS",{"engine":{"status":"NO_SERIES"}}),"MERGE_NO_SERIES")
        self.assertEqual(temporal_pair_cause("VALUE","PASS",{"engine":{"status":"VALUE"}}),"ELIGIBLE")

    def test_matched_cost_pair_requires_same_input_and_coverage(self):
        base = {"status":"PASS","seed":1,"input_sha256":"artificial","base_timestamp_ms":0,
                "source_count":1,"frames":2,"spacing_ms":1000,
                "live_tsdb_before_snapshot":{"block_bytes":10,"blocks":[
                    {"min_time_ms":0,"max_time_ms":2000,"num_samples":2}]}}
        arm = {**base,"live_tsdb_before_snapshot":{**base["live_tsdb_before_snapshot"],"block_bytes":7}}
        self.assertEqual(block_pair(arm,base)["block_byte_difference"],-3)
        self.assertFalse(block_pair({**arm,"input_sha256":"different"},base)["eligible"])


if __name__ == "__main__":
    unittest.main()
