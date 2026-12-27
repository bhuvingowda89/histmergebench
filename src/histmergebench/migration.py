"""Synthetic event-time and telemetry-coverage ledger for bounded migration checks."""

from dataclasses import dataclass
from fractions import Fraction

from .model import Observation, Scope, SLOContract, SourceState, ValidationError
from .oracle import evaluate


@dataclass(frozen=True)
class Event:
    event_id: str
    source_id: str
    event_seconds: Fraction
    latency_text: str
    latency_unit: str = "s"

    def __post_init__(self):
        if not self.event_id or not self.source_id or type(self.event_seconds) is not Fraction or self.event_seconds < 0:
            raise ValidationError("invalid synthetic event")


@dataclass(frozen=True)
class Window:
    window_id: str
    start_seconds: Fraction
    end_seconds: Fraction
    phase: str

    def __post_init__(self):
        if type(self.start_seconds) is not Fraction or type(self.end_seconds) is not Fraction or self.start_seconds >= self.end_seconds:
            raise ValidationError("invalid half-open event window")
        if self.phase not in {"pre", "during", "post", "diagnostic"}:
            raise ValidationError("invalid migration phase")


def select_events(events, window: Window) -> tuple[Event, ...]:
    return tuple(e for e in events if window.start_seconds <= e.event_seconds < window.end_seconds)


def select_range_samples(samples, end_seconds: Fraction, range_seconds: Fraction):
    """PromQL range selection is (end-range,end], unlike the oracle window."""
    if range_seconds <= 0:
        raise ValidationError("range must be positive")
    return tuple((t, value) for t, value in samples if end_seconds - range_seconds < t <= end_seconds)


def coverage_check(expected_event_ids, telemetry_event_ids) -> dict:
    expected = tuple(expected_event_ids)
    observed = tuple(telemetry_event_ids)
    if len(expected) != len(set(expected)):
        raise ValidationError("duplicate event ID in planned workload")
    duplicates = sorted({x for x in observed if observed.count(x) > 1})
    missing = sorted(set(expected) - set(observed))
    unknown = sorted(set(observed) - set(expected))
    reason = ("DUPLICATE_COVERAGE" if duplicates else "UNKNOWN_COVERAGE" if unknown else
              "MISSING_COVERAGE" if missing else "COMPLETE")
    return {"reason": reason, "expected": len(expected), "observed": len(observed),
            "duplicates": duplicates, "missing": missing, "unknown": unknown}


def decimal_seconds(value: Fraction) -> str:
    """Exact finite decimal representation or an explicit unsupported-rational error."""
    denominator = value.denominator
    twos = fives = 0
    while denominator % 2 == 0:
        denominator //= 2
        twos += 1
    while denominator % 5 == 0:
        denominator //= 5
        fives += 1
    if denominator != 1:
        raise ValidationError("event time is not a finite decimal second")
    places = max(twos, fives)
    scaled = value.numerator * (10 ** places // value.denominator)
    if places == 0:
        return str(scaled)
    return f"{scaled // 10**places}.{scaled % 10**places:0{places}d}"


def window_oracle(dataset_id: str, scenario_id: str, window: Window, events, contract: SLOContract,
                  expected_sources: tuple[str, ...]):
    selected = select_events(events, window)
    scope = Scope(dataset_id, scenario_id, window.window_id, "time_window",
                  tuple(SourceState(s, "complete") for s in expected_sources),
                  start_text=decimal_seconds(window.start_seconds), end_text=decimal_seconds(window.end_seconds),
                  time_unit="s", time_origin="synthetic_epoch")
    rows = tuple(Observation(dataset_id, "synthetic", scenario_id, window.window_id,
                             e.event_id, e.source_id, e.latency_text, e.latency_unit,
                             f"synthetic-event:{e.event_id}", timestamp_text=decimal_seconds(e.event_seconds),
                             timestamp_unit="s", timestamp_semantics="event_time",
                             timestamp_origin="synthetic_epoch") for e in selected)
    return scope, rows, evaluate(scope, rows, contract)


def planned_migration_matrix() -> tuple[dict, ...]:
    """Predeclared scenario/coverage types; live results attach separately."""
    types = (
        ("stable_custom_before", "pre", "custom_compatible", "complete"),
        ("custom_removed_boundary", "during", "custom_compatible", "complete"),
        ("exp_downscale_rollout", "during", "exp_3_to_1", "complete"),
        ("exp_upscale_after", "post", "exp_1_to_3", "complete"),
        ("simultaneous_mixed", "during", "custom_and_exp", "complete"),
        ("same_label_switch", "during", "custom_exp_custom", "complete"),
        ("new_label_duplicate", "during", "new_label", "duplicate"),
        ("new_label_missing", "during", "new_label", "missing"),
        ("classic_native_coexist", "during", "classic_and_native", "complete"),
        ("missing_source", "during", "custom_compatible", "missing"),
        ("insufficient_samples", "during", "custom_rate", "insufficient"),
        ("complete_empty", "post", "custom_compatible", "empty"),
        ("ordinary_counter_reset", "during", "custom_rate", "reset"),
        ("stable_after", "post", "exp_uniform", "complete"),
    )
    return tuple({"scenario_id": name, "phase": phase, "representation": rep, "telemetry_state": state,
                  "short_range_seconds": 120, "long_range_seconds": 180} for name, phase, rep, state in types)
