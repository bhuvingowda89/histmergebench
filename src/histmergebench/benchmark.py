"""Synthetic snapshot benchmark pipeline; validates batch before encoding."""

from dataclasses import dataclass
from fractions import Fraction

from .decisions import MethodResult, _result, evaluate_histogram_method
from .histogram import ALIGNED, CUSTOM_A, CUSTOM_B, encode_custom, encode_exponential
from .model import Observation, Scope, SLOContract, ValidationError, validate_batch, exact
from .oracle import evaluate
from .estimators import Estimate

COUNTER_THRESHOLD = exact("200", "ms")


@dataclass(frozen=True)
class GoodEventCounter:
    dataset_id: str
    scenario_id: str
    scope_id: str
    config_id: str
    source_id: str
    threshold_seconds: Fraction
    good: int
    total: int
    provenance_id: str

    def __post_init__(self):
        if self.threshold_seconds != COUNTER_THRESHOLD or type(self.good) is not int or type(self.total) is not int or not 0 <= self.good <= self.total:
            raise ValidationError("invalid fixed good-event counter")


def encode_counter(scope: Scope, source_id: str, observations, provenance_id: str) -> GoodEventCounter:
    """The one allowed raw-to-counter encoding, fixed at 200 ms before queries."""
    from .histogram import _source_rows
    rows = _source_rows(scope, source_id, observations)
    return GoodEventCounter(scope.dataset_id, scope.scenario_id, scope.scope_id, scope.config_id,
                            source_id, COUNTER_THRESHOLD,
                            sum(r.latency_seconds <= COUNTER_THRESHOLD for r in rows), len(rows), provenance_id)


METHODS = (
    ("hetero_custom_merge", "custom", "merge", (CUSTOM_A, CUSTOM_B)),
    ("hetero_custom_local", "custom", "local", (CUSTOM_A, CUSTOM_B)),
    ("uniform_custom_merge", "custom", "merge", (CUSTOM_A, CUSTOM_A)),
    ("uniform_custom_local", "custom", "local", (CUSTOM_A, CUSTOM_A)),
    *((f"uniform_exp_s{s}_merge", "exponential", "merge", (s, s)) for s in (1, 2, 3, 4)),
    *((f"uniform_exp_s{s}_local", "exponential", "local", (s, s)) for s in (1, 2, 3, 4)),
    ("mixed_exp_3_1_merge", "exponential", "merge", (3, 1)),
    ("mixed_exp_3_1_local", "exponential", "local", (3, 1)),
    ("aligned_classic_cumulative", "custom", "merge", (ALIGNED, ALIGNED)),
    ("mixed_custom_exp_merge", "mixed", "merge", (CUSTOM_A, 1)),
    ("mixed_custom_exp_local", "mixed", "local", (CUSTOM_A, 1)),
)


def _encode_method(scope, rows, source_ids, family, layouts, method_id):
    snapshots = []
    for i, source_id in enumerate(source_ids):
        source_rows = tuple(r for r in rows if r.source_id == source_id)
        layout = layouts[i % len(layouts)]
        kind = family if family != "mixed" else ("custom" if i % 2 == 0 else "exponential")
        provenance_id = f"{scope.config_id}:{method_id}:{source_id}:phase4bc.v1"
        snapshot = (encode_custom(scope, source_id, source_rows, layout, provenance_id)
                    if kind == "custom" else encode_exponential(scope, source_id, source_rows, layout, provenance_id))
        snapshots.append(snapshot)
    return tuple(snapshots)


def _counter_result(scope, counters, contract, oracle):
    if scope.source_states is None or any(s.status != "complete" for s in scope.source_states):
        return _result(scope, contract, "counter_200ms", (), oracle, None, "REQUIRED_SOURCE_INCOMPLETE")
    expected = {s.source_id for s in scope.source_states}
    if {c.source_id for c in counters} != expected:
        return _result(scope, contract, "counter_200ms", (), oracle, None, "COUNTER_SOURCE_INCOMPLETE")
    if any((c.dataset_id, c.scenario_id, c.scope_id, c.config_id) !=
           (scope.dataset_id, scope.scenario_id, scope.scope_id, scope.config_id) for c in counters):
        raise ValidationError("counter identity mismatch")
    if contract.threshold_seconds != COUNTER_THRESHOLD:
        return _result(scope, contract, "counter_200ms", (), oracle, None, "COUNTER_THRESHOLD_UNSUPPORTED", sum(c.total for c in counters))
    n = sum(c.total for c in counters)
    if oracle.status == "UNDEFINED_EMPTY":
        return _result(scope, contract, "counter_200ms", (), oracle, None, "EMPTY_COMPLETE_SCOPE")
    if oracle.status not in {"PASS", "BREACH"} or n != oracle.n:
        raise ValidationError("counter and oracle totals disagree")
    k = sum(c.good for c in counters)
    estimate = Estimate(n, float(Fraction(k, n)), k, k, "EXACT_FIXED_COUNTER")
    return _result(scope, contract, "counter_200ms", (), oracle, estimate)


def run_batch(batch, contracts):
    """Return paired oracle/method cases. No query-specific encoding or repartitioning."""
    prepared = validate_batch(batch)
    query_contracts = tuple(contracts)
    if any(type(c) is not SLOContract for c in query_contracts):
        raise ValidationError("contracts must be SLOContract objects")
    cases = []
    for scope, rows in prepared:
        source_ids = tuple(sorted(s.source_id for s in scope.source_states if s.status == "complete")) if scope.source_states is not None else ()
        snapshots_by_method = {}
        for method_id, family, mode, layouts in METHODS:
            snapshots_by_method[method_id] = (_encode_method(scope, rows, source_ids, family, layouts, method_id)
                                              if source_ids else ())
        counters = tuple(encode_counter(scope, source_id, (r for r in rows if r.source_id == source_id),
                                        f"{scope.config_id}:counter-200ms:{source_id}") for source_id in source_ids)
        for contract in query_contracts:
            oracle = evaluate(scope, rows, contract)
            methods = []
            for method_id, _, mode, _ in METHODS:
                methods.append(evaluate_histogram_method(scope, snapshots_by_method[method_id],
                                                         contract, method_id, mode, oracle))
            methods.append(_counter_result(scope, counters, contract, oracle))
            cases.append({"dataset_id": scope.dataset_id, "scenario_id": scope.scenario_id,
                          "scope_id": scope.scope_id, "contract_id": contract.contract_id,
                          "oracle": oracle, "methods": tuple(methods)})
    return tuple(cases)


def cases_to_dict(cases):
    return [{"dataset_id": c["dataset_id"], "scenario_id": c["scenario_id"],
             "scope_id": c["scope_id"], "contract_id": c["contract_id"],
             "oracle": c["oracle"].to_dict(), "methods": [m.to_dict() for m in c["methods"]]}
            for c in cases]
