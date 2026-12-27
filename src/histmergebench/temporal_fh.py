"""Final temporal plan with oracle windows matched to each declared rate lookback."""

from fractions import Fraction
import random

from .migration import Event, Window, coverage_check, select_events, window_oracle
from .model import SLOContract, ValidationError

EVALUATION_ENDS = {"pre": 180, "during": 270, "post": 360}
CONTRACT = SLOContract("temporal_t200ms_q0.95", "200", "ms", "0.95")


def events_for_sample(events, entry, scenario, config):
    """The single encoder/planner rule for cumulative series membership."""
    source, at, epoch = entry["source_id"], entry["sample_second"], entry["label_epoch"]
    transition = config["temporal"]["transition_offsets_seconds"][
        "source_subset_0" if int(source[1:]) % 2 == 0 else "source_subset_1"]
    minimum = (transition if epoch in {"new", "duplicate_new"} else
               transition if scenario == "ordinary_counter_reset" and at >= transition else 0)
    return tuple(e for e in events if e.source_id == source and minimum <= e.event_seconds < at)


def represented_events(events, schedule, scenario, config, start, end):
    """One latest cumulative snapshot per distinct source/epoch series at evaluation time."""
    latest = {}
    for entry in schedule:
        if entry["sample_second"] <= end:
            key = (entry["source_id"], entry["label_epoch"])
            if key not in latest or entry["sample_second"] > latest[key]["sample_second"]:
                latest[key] = entry
    members = {}
    for key, entry in latest.items():
        for event in events_for_sample(events, entry, scenario, config):
            if start <= event.event_seconds < end:
                members.setdefault(event.event_id, set()).add(key)
    return members


def sample_diagnostics(events, schedule, scenario, config, start, end, sources):
    """Representation and observed cumulative deltas; neither is a PromQL rate count."""
    per_series = {}
    for entry in schedule:
        at = entry["sample_second"]
        if start < at <= end:
            key = (entry["source_id"], entry["label_epoch"])
            per_series.setdefault(key, []).append((at, len(events_for_sample(events, entry, scenario, config))))
    result = {}
    for source in sources:
        series = {epoch: sorted(samples) for (src, epoch), samples in per_series.items() if src == source}
        intervals = [b[0] - a[0] for samples in series.values() for a, b in zip(samples, samples[1:])]
        deltas = [b[1] - a[1] for samples in series.values() for a, b in zip(samples, samples[1:])]
        result[source] = {"samples_per_label_epoch": {k: len(v) for k, v in series.items()},
                          "intervals_seconds": intervals, "max_sample_gap_seconds": max(intervals, default=None),
                          "observed_cumulative_deltas": deltas,
                          "has_rate_pair": any(len(v) >= 2 for v in series.values()),
                          "negative_delta_seen": any(delta < 0 for delta in deltas)}
    return result


def realization(config, scenario, seed, source_count):
    plan = config["temporal"]
    if scenario not in plan["scenario_types"] or seed not in plan["final_seeds"] + plan["dev_seeds"] or source_count not in plan["source_counts"]:
        raise ValidationError("undeclared temporal realization")
    sources = tuple(f"s{i:02d}" for i in range(source_count))
    events = generated_events(config, scenario, seed, source_count)
    schedule = []
    for sample_time in range(0, 361, plan["sample_cadence_seconds"]):
        for index, source in enumerate(sources):
            transition = plan["transition_offsets_seconds"]["source_subset_0" if index % 2 == 0 else "source_subset_1"]
            if scenario in {"missing_source", "new_label_missing"} and index % 2 == 1 and transition <= sample_time < transition + 90:
                continue
            if scenario == "insufficient_samples" and index % 2 == 1 and transition <= sample_time < transition + 90 and sample_time != transition:
                continue
            if scenario == "simultaneous_mixed":
                family = "custom" if index % 2 == 0 else "exp3"
            elif scenario == "exp_downscale_rollout":
                family = "exp3" if sample_time < transition else "exp1"
            elif scenario == "exp_upscale_after":
                family = "exp1" if sample_time < transition else "exp3"
            elif scenario == "same_label_switch":
                family = "custom" if sample_time < transition else "exp1"
                if scenario == "same_label_switch" and sample_time >= transition + 90:
                    family = "custom"
            elif scenario == "custom_removed_boundary":
                family = "custom_full" if sample_time < transition else "custom_reduced"
            elif scenario == "stable_after":
                family = "exp3"
            elif scenario == "classic_native_coexist":
                family = "classic" if index % 2 == 0 else "custom"
            else:
                family = "custom"
            schedule.append({"sample_second": sample_time, "source_id": source, "family": family,
                             "label_epoch": "new" if scenario in {"new_label_duplicate", "new_label_missing"} and sample_time >= transition else "old",
                             "intended_state": ("reset" if scenario == "ordinary_counter_reset" and sample_time == transition else
                                                "insufficient" if scenario == "insufficient_samples" and sample_time == transition else
                                                "normal")})
            if scenario == "new_label_duplicate" and index % 2 == 0 and transition <= sample_time < transition + 90:
                schedule.append({"sample_second": sample_time, "source_id": source, "family": family,
                                 "label_epoch": "duplicate_new", "intended_state": "duplicate_event_coverage"})
    windows = []
    for phase, end in EVALUATION_ENDS.items():
        for lookback in plan["lookbacks_seconds"]:
            start = end - lookback
            window = Window(f"{scenario}:{seed}:{source_count}:{phase}:w{lookback}", Fraction(start), Fraction(end), phase)
            _, rows, oracle = window_oracle("synthetic-temporal", scenario, window, events, CONTRACT, sources)
            selected = select_events(events, window)
            expected_ids = tuple(e.event_id for e in selected)
            members = represented_events(events, schedule, scenario, config, start, end)
            observed_ids = [event_id for event_id, labels in members.items() for _ in labels]
            coverage = coverage_check(expected_ids, observed_ids)
            windows.append({"case_id": f"mig:{scenario}:{source_count}:{seed}:{phase}:w{lookback}",
                            "phase": phase, "lookback_seconds": lookback,
                            "event_window": {"start_inclusive": start, "end_exclusive": end},
                            "promql_range": {"start_exclusive": start, "end_inclusive": end},
                            "oracle": oracle.to_dict(), "event_count": len(rows),
                            "telemetry_event_coverage": {"reason": coverage["reason"],
                                                         "expected": coverage["expected"],
                                                         "observed": coverage["observed"],
                                                         "duplicate_count": len(coverage["duplicates"]),
                                                         "missing_count": len(coverage["missing"]),
                                                         "distinct_series": len({key for labels in members.values() for key in labels}),
                                                         "definition": "latest cumulative sample per source/label epoch; represented event IDs in oracle window, not PromQL rate coverage"},
                            "expected_event_ids_sha256": __import__("hashlib").sha256("\n".join(r.observation_id for r in rows).encode()).hexdigest(),
                            "engine_status": "PLANNED_NOT_EXECUTED"})
    return {"scenario_id": scenario, "seed": seed, "source_count": source_count,
            "sources": list(sources), "sample_schedule": schedule,
            "windows": windows, "event_generation": {"events": len(events), "event_spacing": "3,7,11,15,19 seconds into each 30s frame"}}


def generated_events(config, scenario, seed, source_count):
    plan = config["temporal"]
    if scenario not in plan["scenario_types"] or seed not in plan["final_seeds"] + plan["dev_seeds"] or source_count not in plan["source_counts"]:
        raise ValidationError("undeclared temporal realization")
    sources = tuple(f"s{i:02d}" for i in range(source_count))
    rng = random.Random(seed ^ sum(ord(x) for x in scenario) ^ source_count)
    events = []
    for tick in range(0, 360, plan["sample_cadence_seconds"]):
        if scenario == "complete_empty" and tick >= 270:
            continue
        for index, source in enumerate(sources):
            for local in range(plan["events_per_source_per_30s"]):
                # Event is strictly between sample boundaries; no accidental endpoint overlap.
                t = Fraction(tick + 3 + local * 4)
                latency = 225 + rng.randrange(-10, 11) if scenario in {"same_label_switch", "simultaneous_mixed", "near_threshold_bimodal"} and local == 0 else 160 + rng.randrange(-20, 21)
                event_id = f"{scenario}:{seed}:{source}:{tick}:{local}"
                events.append(Event(event_id, source, t, str(latency), "ms"))
    return tuple(events)
