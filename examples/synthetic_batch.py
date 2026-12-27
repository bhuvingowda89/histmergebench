"""Two disjoint file-order pilot cohorts, checked as one batch before evaluation."""

from histmergebench import Observation, Scope, SLOContract, SourceState, evaluate_batch


def main():
    batch = []
    for cohort_id, raw_id, latency in (("cohort-1", "r1", "200"), ("cohort-2", "r2", "400")):
        scope = Scope("synthetic-batch", "scenario-1", cohort_id, "file_order",
                      (SourceState("A", "complete"),))
        row = Observation("synthetic-batch", "synthetic", "scenario-1", cohort_id,
                          raw_id, "A", latency, "ms", f"synthetic-origin:{raw_id}")
        batch.append((scope, (row,)))
    results = evaluate_batch(batch, (SLOContract("slo", "300", "ms", "1"),))
    assert [(r[0].status, r[0].k, r[0].n) for r in results] == [("PASS", 1, 1), ("BREACH", 0, 1)]
    print("batch_validation=PASS cohorts=2 decisions=PASS,BREACH")


if __name__ == "__main__":
    main()
