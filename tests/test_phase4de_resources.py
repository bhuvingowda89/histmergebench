import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from histmergebench.resources import (ARMS, EVENTS_PER_SOURCE_FRAME, FRAMES, SOURCES, SPACING_MS,
                                      _series_for_frame, _tsdb_sizes, _wait_for_live_block, run_repetitions, workload)
from histmergebench.remote_write import request_v2, snappy_block


class Phase4DEResourceTests(unittest.TestCase):
    def test_deterministic_workload_and_matched_arm_inputs(self):
        scope, frames, digest = workload(42)
        _, repeated, repeated_digest = workload(42)
        self.assertEqual(digest, repeated_digest)
        self.assertNotEqual(digest, workload(43)[2])
        self.assertEqual(len(frames), FRAMES)
        self.assertEqual(sum(len(frame[source]) for source in SOURCES for frame in frames[-1:]),
                         len(SOURCES) * FRAMES * EVENTS_PER_SOURCE_FRAME)
        self.assertEqual([r.latency_text for r in frames[0][SOURCES[0]]],
                         [r.latency_text for r in repeated[0][SOURCES[0]]])
        counts = {}
        for arm in ARMS:
            series = _series_for_frame(scope, frames[0], arm, 1700000000000, 1699999640000)
            counts[arm] = (len(series), sum(bool(s.histograms) for s in series),
                           sum(bool(s.samples) for s in series))
            self.assertTrue(request_v2(series))
            self.assertTrue(snappy_block(request_v2(series)))
        self.assertEqual(counts["custom_hetero"], (16, 16, 0))
        self.assertEqual(counts["exp_mixed_3_1"], (16, 16, 0))
        self.assertEqual(counts["counter_200ms"], (32, 0, 32))
        self.assertGreater(counts["classic_aligned"][0], counts["counter_200ms"][0])

    def test_tsdb_accounting_separates_blocks_wal_and_head(self):
        with tempfile.TemporaryDirectory(dir="/private/tmp") as directory:
            root = Path(directory)
            block = root / "01SYNTHETICBLOCK"
            block.mkdir()
            (block / "meta.json").write_text(json.dumps({"minTime": 1, "maxTime": 2,
                                                           "stats": {"numSamples": 4},
                                                           "compaction": {"level": 1}}))
            (block / "index").write_bytes(b"index")
            (root / "wal").mkdir()
            (root / "wal" / "00000001").write_bytes(b"wal")
            (root / "chunks_head").mkdir()
            (root / "chunks_head" / "000001").write_bytes(b"head")
            sizes = _tsdb_sizes(root)
            self.assertEqual((sizes["wal_bytes"], sizes["head_chunks_bytes"], sizes["blocks"][0]["num_samples"]), (3, 4, 4))
            self.assertGreater(sizes["block_bytes"], 0)
            live, history = _wait_for_live_block(root, timeout_seconds=0)
            self.assertEqual(live["blocks"][0]["num_samples"], 4)
            self.assertEqual(len(history), 1)

    def test_compaction_schedule_span(self):
        self.assertEqual(SPACING_MS, 720000)
        self.assertEqual((FRAMES - 1) * SPACING_MS, 276 * 60 * 1000)

    def test_replicate_arms_share_base_timestamp(self):
        calls = []
        def fake_run_arm(executable, root, arm, seed, run_id, base_ms):
            calls.append((seed, arm, base_ms))
            return {"run_id": run_id, "seed": seed, "input_sha256": str(seed)}, []
        with tempfile.TemporaryDirectory(dir="/private/tmp") as directory:
            with patch("histmergebench.resources.run_arm", side_effect=fake_run_arm):
                result, _ = run_repetitions(Path("/fake/prometheus"), Path(directory), seeds=(42, 43, 44))
        self.assertEqual(len(result["runs"]), 27)
        for seed in (42, 43, 44):
            bases = {base for item_seed, _, base in calls if item_seed == seed}
            self.assertEqual(len(bases), 1)
