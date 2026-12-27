"""1,200 bounded cases, seed 4042026; reference parses integers independently."""

import random
import unittest
from dataclasses import replace

from histmergebench import Observation, Scope, SLOContract, SourceState, evaluate


class PropertyTests(unittest.TestCase):
    def test_seeded_invariants_1200(self):
        rng = random.Random(4042026)
        s = Scope("synthetic", "scenario", "cohort", "file_order",
                  (SourceState("A", "complete"), SourceState("B", "complete")))
        for case in range(1200):
            n = rng.randrange(1, 51)
            values = [rng.randrange(0, 1001) for _ in range(n)]
            threshold = rng.randrange(0, 1001)
            q_num = rng.randrange(0, 101)
            c = SLOContract("c", str(threshold), "ms", f"{q_num // 100}.{q_num % 100:02d}")
            rows = [Observation("synthetic", "synthetic", "scenario", "cohort", str(i),
                                "A" if i % 5 else "B", str(value), "ms", f"case:{case}:{i}")
                    for i, value in enumerate(values)]
            result = evaluate(s, rows, c)
            # Independent integer enumeration and integer target cross product.
            ref_k = len([v for v in values if v <= threshold])
            self.assertEqual((result.k, result.n, result.status),
                             (ref_k, n, "PASS" if ref_k * 100 >= n * q_num else "BREACH"))
            shuffled = rows[:]
            rng.shuffle(shuffled)
            self.assertEqual(evaluate(s, shuffled, c).to_dict(), result.to_dict())
            reassigned = [replace(r, source_id="A" if rng.randrange(2) else "B") for r in rows]
            self.assertEqual((evaluate(s, reassigned, c).k, evaluate(s, reassigned, c).status),
                             (ref_k, result.status))
            # Components are complete under their own declared source manifests.
            a = [r for r in rows if r.source_id == "A"]
            b = [r for r in rows if r.source_id == "B"]
            sa = replace(s, source_states=(SourceState("A", "complete"),))
            sb = replace(s, source_states=(SourceState("B", "complete"),))
            ra, rb = evaluate(sa, a, c), evaluate(sb, b, c)
            self.assertEqual((ra.k + rb.k, ra.n + rb.n), (result.k, result.n))
            higher = evaluate(s, rows, SLOContract("higher", str(threshold + 1), "ms", c.target_text))
            self.assertGreaterEqual(higher.k, result.k)
            if result.status == "PASS":
                self.assertEqual(higher.status, "PASS")
            low_num, high_num = sorted((q_num, rng.randrange(0, 101)))
            low = evaluate(s, rows, SLOContract("lowerq", str(threshold), "ms", f"{low_num // 100}.{low_num % 100:02d}"))
            high = evaluate(s, rows, SLOContract("higherq", str(threshold), "ms", f"{high_num // 100}.{high_num % 100:02d}"))
            if high.status == "PASS":
                self.assertEqual(low.status, "PASS")
            # Positive exact conversion: integer ms -> decimal seconds.
            converted = [replace(r, latency_text=f"{int(r.latency_text) / 1000:.3f}", latency_unit="s") for r in rows]
            cs = SLOContract("seconds", f"{threshold / 1000:.3f}", "s", c.target_text)
            self.assertEqual((evaluate(s, converted, cs).k, evaluate(s, converted, cs).status),
                             (result.k, result.status))
