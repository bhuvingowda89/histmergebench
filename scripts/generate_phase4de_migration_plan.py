"""Deterministic synthetic per-window plan; no engine outcomes are invented."""

import json
from fractions import Fraction
from pathlib import Path

from histmergebench.migration import Event, Window, coverage_check, planned_migration_matrix, window_oracle
from histmergebench.model import SLOContract

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = SLOContract("migration-q95", "0.2", "s", "0.95")


def build():
    windows = (("pre", 0, 60), ("during", 60, 120), ("post", 120, 180))
    ledger = []
    for plan in planned_migration_matrix():
        scenario = plan["scenario_id"]
        events = []
        for phase, start, end in windows:
            if scenario == "complete_empty" and phase == "post":
                continue
            for source in ("A", "B"):
                for i in range(5):
                    event_id = f"{scenario}:{phase}:{source}:{i}"
                    latency = "0.31" if phase == "during" and i == 0 else "0.15"
                    events.append(Event(event_id, source, Fraction(start + 10 + i), latency))
        for phase, start, end in windows:
            window = Window(f"{scenario}:{phase}", Fraction(start), Fraction(end), phase)
            scope, rows, oracle = window_oracle("synthetic-migration", scenario, window, events, CONTRACT, ("A", "B"))
            expected_ids = tuple(r.observation_id for r in rows)
            observed_ids = list(expected_ids)
            if phase == "during" and scenario == "new_label_duplicate" and observed_ids:
                observed_ids.append(observed_ids[0])
            if phase == "during" and scenario in {"new_label_missing", "missing_source"}:
                observed_ids = [r.observation_id for r in rows if r.source_id != "B"]
            coverage = coverage_check(expected_ids, observed_ids)
            samples = {"A": 2, "B": 2}
            if phase == "during" and scenario == "insufficient_samples":
                samples["B"] = 1
            ledger.append({
                "scenario_id": scenario, "phase": phase, "window_id": window.window_id,
                "event_interval": {"start_seconds": start, "end_seconds_exclusive": end},
                "promql_range_interval": {"start_seconds_exclusive": start, "end_seconds_inclusive": end},
                "expected_event_ids": list(expected_ids), "expected_event_count": len(rows),
                "expected_sources": ["A", "B"], "telemetry_event_ids": observed_ids,
                "telemetry_coverage": coverage, "samples_per_series": samples,
                "representation": plan["representation"], "planned_telemetry_state": plan["telemetry_state"],
                "oracle": oracle.to_dict(), "engine_status": "BLOCKED_NOT_EXECUTED",
                "engine_numerator": None, "engine_denominator": None,
                "point_decision": "UNAVAILABLE", "bound_decision": "UNAVAILABLE",
                "warnings": None, "infos": None,
            })
    summary = {
        "planned_windows": len(ledger), "window_duration_seconds": 60,
        "planned_phase_windows": {phase: sum(r["phase"] == phase for r in ledger) for phase, _, _ in windows},
        "planned_phase_exposure_seconds": {phase: 60 * sum(r["phase"] == phase for r in ledger) for phase, _, _ in windows},
        "oracle_pass": sum(r["oracle"]["status"] == "PASS" for r in ledger),
        "oracle_breach": sum(r["oracle"]["status"] == "BREACH" for r in ledger),
        "oracle_undefined_empty": sum(r["oracle"]["status"] == "UNDEFINED_EMPTY" for r in ledger),
        "coverage_duplicate": sum(r["telemetry_coverage"]["reason"] == "DUPLICATE_COVERAGE" for r in ledger),
        "coverage_missing": sum(r["telemetry_coverage"]["reason"] == "MISSING_COVERAGE" for r in ledger),
        "engine_decided": 0, "engine_unavailable": len(ledger),
        "false_breach": None, "missed_breach": None,
        "note": "Planned synthetic windows only; no live engine query was executed in this sandbox.",
    }
    return {"version": "phase4de.v1", "plan": list(planned_migration_matrix()),
            "windows": ledger, "summary": summary}


if __name__ == "__main__":
    print(json.dumps(build(), sort_keys=True, indent=2))
