"""Count-bound certification and explicit point/no-result decisions."""

from dataclasses import dataclass
from fractions import Fraction

from .aggregate import IncompatibleMerge, merge_native
from .estimators import Estimate, POINT_TOLERANCE, combine_local, estimate_snapshot
from .histogram import Snapshot
from .model import Scope, SLOContract, ValidationError, SCHEMA_VERSION
from .oracle import OracleResult
from .serialization import fraction, canonical_json

RESULT_VERSION = "phase4bc.v1"


@dataclass(frozen=True)
class MethodResult:
    dataset_id: str
    scenario_id: str
    scope_id: str
    config_id: str
    contract_id: str
    method_id: str
    representation: tuple[str, ...]
    n: int | None
    point: float | None
    lower: Fraction | None
    upper: Fraction | None
    point_decision: str
    bound_decision: str
    reason: str
    near_target: bool
    occupied_bins: int
    logical_boundaries: int
    source_status: tuple[tuple[str, str], ...]
    oracle: OracleResult
    version: str = RESULT_VERSION

    def to_dict(self):
        return {"version": self.version, "dataset_id": self.dataset_id, "scenario_id": self.scenario_id,
                "scope_id": self.scope_id, "config_id": self.config_id, "contract_id": self.contract_id,
                "method_id": self.method_id, "representation": list(self.representation), "n": self.n,
                "point": self.point, "lower": None if self.lower is None else fraction(self.lower),
                "upper": None if self.upper is None else fraction(self.upper),
                "point_decision": self.point_decision, "bound_decision": self.bound_decision,
                "reason": self.reason, "near_target": self.near_target,
                "occupied_bins": self.occupied_bins, "logical_boundaries": self.logical_boundaries,
                "source_status": [{"source_id": s, "status": v} for s, v in self.source_status],
                "oracle": self.oracle.to_dict()}

    def to_json(self):
        return canonical_json(self.to_dict())


def point_decision(point: float | None, target: Fraction) -> str:
    # Explicit binary64 convention: convert q once to nearest binary64; no epsilon.
    return "UNAVAILABLE" if point is None else ("PASS" if point >= float(target) else "BREACH")


def bound_decision(lower: Fraction | None, upper: Fraction | None, target: Fraction) -> str:
    if lower is None or upper is None:
        return "UNAVAILABLE"
    if lower >= target:
        return "PASS"
    if upper < target:
        return "BREACH"
    return "INDETERMINATE"


def _result(scope, contract, method_id, snapshots, oracle, estimate, reason=None, known_n=None):
    states = tuple(sorted((s.source_id, s.status) for s in scope.source_states)) if scope.source_states is not None else ()
    point = None if estimate is None else estimate.point
    lower = None if estimate is None else estimate.lower
    upper = None if estimate is None else estimate.upper
    n = (estimate.n if estimate is not None else known_n)
    representation = (("exact_counter:200ms",) if method_id == "counter_200ms" else
                      tuple(sorted((f"{s.source_id}:exponential:s{s.layout}" if s.family == "exponential" else
                                    f"{s.source_id}:custom:" + ",".join(f"{b.numerator}/{b.denominator}" for b in s.layout))
                                   for s in snapshots)))
    return MethodResult(scope.dataset_id, scope.scenario_id, scope.scope_id, scope.config_id,
                        contract.contract_id, method_id,
                        representation,
                        n, point, lower, upper, point_decision(point, contract.target),
                        bound_decision(lower, upper, contract.target),
                        reason or (estimate.reason if estimate is not None else "UNAVAILABLE"),
                        point is not None and abs(point - float(contract.target)) <= POINT_TOLERANCE,
                        sum(s.occupied_bins for s in snapshots), sum(s.logical_boundaries for s in snapshots),
                        states, oracle)


def evaluate_histogram_method(scope: Scope, snapshots, contract: SLOContract,
                              method_id: str, mode: str, oracle: OracleResult) -> MethodResult:
    if type(scope) is not Scope or type(contract) is not SLOContract or type(oracle) is not OracleResult or mode not in {"merge", "local"}:
        raise ValidationError("invalid method evaluation inputs")
    if (oracle.dataset_id, oracle.scenario_id, oracle.scope_id, oracle.contract_id) != (scope.dataset_id, scope.scenario_id, scope.scope_id, contract.contract_id):
        raise ValidationError("oracle identity mismatch")
    items = tuple(snapshots)
    if any(type(s) is not Snapshot for s in items):
        raise ValidationError("method requires validated snapshots")
    if scope.source_states is None or any(s.status != "complete" for s in scope.source_states):
        return _result(scope, contract, method_id, items, oracle, None, "REQUIRED_SOURCE_INCOMPLETE")
    expected = {s.source_id for s in scope.source_states}
    if len(items) != len(expected) or {s.source_id for s in items} != expected:
        return _result(scope, contract, method_id, items, oracle, None, "SNAPSHOT_SOURCE_INCOMPLETE")
    for snapshot in items:
        if (snapshot.dataset_id, snapshot.scenario_id, snapshot.scope_id, snapshot.config_id) != (scope.dataset_id, scope.scenario_id, scope.scope_id, scope.config_id):
            raise ValidationError("snapshot identity mismatch")
    if oracle.status == "UNDEFINED_INCOMPLETE":
        return _result(scope, contract, method_id, items, oracle, None, "ORACLE_INCOMPLETE")
    if oracle.status == "UNDEFINED_EMPTY":
        if any(s.n != 0 for s in items):
            raise ValidationError("histogram counts disagree with empty oracle")
        return _result(scope, contract, method_id, items, oracle, None, "EMPTY_COMPLETE_SCOPE")
    if sum(s.n for s in items) != oracle.n:
        raise ValidationError("histogram total disagrees with raw oracle")
    if mode == "local":
        estimate = combine_local(items, contract)
    else:
        try:
            estimate = estimate_snapshot(merge_native(items), contract)
        except IncompatibleMerge:
            return _result(scope, contract, method_id, items, oracle, None, "MIXED_FAMILY_MERGE_UNAVAILABLE", sum(s.n for s in items))
    if estimate.lower is not None and not estimate.lower <= oracle.compliance <= estimate.upper:
        raise ValidationError("count bounds do not contain raw oracle")
    return _result(scope, contract, method_id, items, oracle, estimate)
