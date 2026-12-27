"""Coverage-safe descriptive resource accounting; no unmatched live-block comparisons."""

import hashlib
import random

from .model import Observation, Scope, SourceState
from .resources import SOURCES, FRAMES, EVENTS_PER_SOURCE_FRAME

from .model import ValidationError


def final_workload(seed: int, mode: str):
    """One deterministic raw stream shared by every arm for this seed/workload."""
    if mode not in {"smooth", "near_threshold_mixed"}:
        raise ValidationError("undeclared resource workload")
    rng = random.Random(seed ^ (0x51A7 if mode == "smooth" else 0x7A19))
    scope = Scope(f"synthetic-resource-{seed}-{mode}", mode, "all-frames", "file_order",
                  tuple(SourceState(source, "complete") for source in SOURCES),
                  config_id="phase4fh-resource-v1")
    cumulative = {source: [] for source in SOURCES}
    frames = []
    digest = hashlib.sha256()
    for frame in range(FRAMES):
        for source_index, source in enumerate(SOURCES):
            for local in range(EVENTS_PER_SOURCE_FRAME):
                if mode == "smooth":
                    micros = round(max(0, rng.lognormvariate(5.15, .4)) * 1000)
                else:
                    center = 185000 if (source_index + local) % 2 == 0 else 215000
                    micros = max(0, center + rng.randrange(-12000, 12001))
                event_id = f"{source}:{frame}:{local}"
                digest.update(f"{event_id}:{micros}\n".encode())
                cumulative[source].append(Observation(scope.dataset_id, "synthetic", scope.scenario_id,
                                                     scope.scope_id, event_id, source, str(micros), "us",
                                                     f"phase4fh-resource:{seed}:{mode}:{event_id}"))
        frames.append({source: tuple(cumulative[source]) for source in SOURCES})
    return scope, tuple(frames), digest.hexdigest()


def represented_frames(run):
    base = run["base_timestamp_ms"]
    spacing = run["spacing_ms"]
    frames = range(run["frames"])
    return tuple(sorted({index for block in run["live_tsdb_before_snapshot"]["blocks"] for index in frames
                         if block["min_time_ms"] <= base + index * spacing < block["max_time_ms"]}))


def block_pair(a, b):
    if a["status"] != "PASS" or b["status"] != "PASS":
        return {"eligible": False, "reason": "FAILED_OR_PARTIAL_RUN", "block_byte_difference": None}
    if a["seed"] != b["seed"] or a["input_sha256"] != b["input_sha256"] or a["base_timestamp_ms"] != b["base_timestamp_ms"]:
        return {"eligible": False, "reason": "UNMATCHED_INPUT_OR_TIME", "block_byte_difference": None}
    if a["source_count"] != b["source_count"] or a["frames"] != b["frames"] or a["spacing_ms"] != b["spacing_ms"]:
        return {"eligible": False, "reason": "UNMATCHED_LOGICAL_WORKLOAD", "block_byte_difference": None}
    intervals_a = tuple(sorted((x["min_time_ms"], x["max_time_ms"]) for x in a["live_tsdb_before_snapshot"]["blocks"] if x["num_samples"] > 0))
    intervals_b = tuple(sorted((x["min_time_ms"], x["max_time_ms"]) for x in b["live_tsdb_before_snapshot"]["blocks"] if x["num_samples"] > 0))
    frames_a, frames_b = represented_frames(a), represented_frames(b)
    if intervals_a != intervals_b or frames_a != frames_b:
        return {"eligible": False, "reason": "MISMATCHED_LIVE_BLOCK_COVERAGE",
                "intervals_a": intervals_a, "intervals_b": intervals_b,
                "frames_a": frames_a, "frames_b": frames_b, "block_byte_difference": None}
    return {"eligible": True, "reason": "MATCHED_LIVE_BLOCK_COVERAGE",
            "covered_frames": frames_a, "block_byte_difference":
            a["live_tsdb_before_snapshot"]["block_bytes"] - b["live_tsdb_before_snapshot"]["block_bytes"]}


def summarize_approved_smoke(runs):
    if len(runs) != 27:
        raise ValidationError("approved smoke must have 27 runs")
    grouped = {}
    for run in runs:
        grouped.setdefault(run["seed"], {})[run["arm"]] = run
    checks = []
    for seed, arms in sorted(grouped.items()):
        baseline = arms["classic_aligned"]
        for arm, run in sorted(arms.items()):
            if arm == "classic_aligned":
                continue
            item = block_pair(run, baseline)
            checks.append({"seed": seed, "arm": arm, "baseline": "classic_aligned", **item})
    return {"context": "approved Phase4DE Mac smoke, accounting DEV only; never final inference",
            "pairs_checked": len(checks), "matched_pairs": sum(x["eligible"] for x in checks),
            "unpaired_pairs": sum(not x["eligible"] for x in checks), "checks": checks}
