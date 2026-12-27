"""Exact raw-observation ground truth. Incomplete scopes have no full-scope counts."""

from dataclasses import dataclass
from fractions import Fraction
import re

from .model import Observation, Scope, SLOContract, ValidationError, SCHEMA_VERSION, ident, exact
from .serialization import fingerprint, fraction, canonical_json


@dataclass(frozen=True)
class OracleResult:
    dataset_id: str
    scenario_id: str
    scope_id: str
    contract_id: str
    status: str
    k: int | None
    n: int | None
    compliance: Fraction | None
    source_status: tuple[tuple[str, str], ...]
    reason_code: str
    config_id: str
    input_fingerprint: str
    target: Fraction
    threshold_seconds: Fraction
    role: str
    schema_version: str = SCHEMA_VERSION

    def __post_init__(self):
        if self.schema_version != SCHEMA_VERSION:
            raise ValidationError("unsupported result schema")
        for name in ("dataset_id", "scenario_id", "scope_id", "contract_id", "config_id"):
            ident(getattr(self, name), name)
        if type(self.role) is not str or self.role not in {"synthetic", "exploratory", "reserved"}:
            raise ValidationError("invalid result role")
        if self.role == "reserved":
            raise ValidationError("reserved oracle results are not authorized in Phase 4A-R1")
        if type(self.input_fingerprint) is not str or re.fullmatch(r"[0-9a-f]{64}", self.input_fingerprint) is None:
            raise ValidationError("invalid input fingerprint shape")
        if type(self.target) is not Fraction or not 0 <= self.target <= 1:
            raise ValidationError("invalid exact result target")
        if type(self.threshold_seconds) is not Fraction or self.threshold_seconds < 0:
            raise ValidationError("invalid exact result threshold")
        if type(self.source_status) is not tuple or any(type(s) is not tuple or len(s) != 2 for s in self.source_status):
            raise ValidationError("invalid source status structure")
        ids = []
        for source_id, status in self.source_status:
            ident(source_id, "source_id")
            if type(status) is not str or status not in {"complete", "incomplete", "missing"}:
                raise ValidationError("invalid source status")
            ids.append(source_id)
        if ids != sorted(set(ids)):
            raise ValidationError("source statuses must have unique sorted IDs")
        if type(self.status) is not str or type(self.reason_code) is not str:
            raise ValidationError("status and reason must be strings")
        if self.status in {"PASS", "BREACH"}:
            if self.reason_code != "COMPLETE" or type(self.k) is not int or type(self.n) is not int:
                raise ValidationError("defined result requires integer counts and COMPLETE reason")
            if self.n <= 0 or self.k < 0 or self.k > self.n:
                raise ValidationError("invalid defined result counts")
            if type(self.compliance) is not Fraction or self.compliance != Fraction(self.k, self.n):
                raise ValidationError("result compliance disagrees with counts")
            expected = "PASS" if self.k * self.target.denominator >= self.n * self.target.numerator else "BREACH"
            if self.status != expected:
                raise ValidationError("result status disagrees with exact target")
            if any(status != "complete" for _, status in self.source_status):
                raise ValidationError("defined result has incomplete source")
        elif self.status == "UNDEFINED_EMPTY":
            if self.reason_code != "EMPTY_COMPLETE_SCOPE" or type(self.k) is not int or type(self.n) is not int or (self.k, self.n) != (0, 0) or self.compliance is not None:
                raise ValidationError("invalid empty result")
            if any(status != "complete" for _, status in self.source_status):
                raise ValidationError("empty result has incomplete source")
        elif self.status == "UNDEFINED_INCOMPLETE":
            if self.reason_code not in {"UNKNOWN_COMPLETENESS", "REQUIRED_SOURCE_INCOMPLETE"} or self.k is not None or self.n is not None or self.compliance is not None:
                raise ValidationError("invalid incomplete result")
            if self.reason_code == "UNKNOWN_COMPLETENESS" and self.source_status:
                raise ValidationError("unknown completeness cannot have source manifest")
            if self.reason_code == "REQUIRED_SOURCE_INCOMPLETE" and not any(status != "complete" for _, status in self.source_status):
                raise ValidationError("incomplete reason requires incomplete source")
        else:
            raise ValidationError("unknown result status")

    def to_dict(self) -> dict:
        return {"schema_version": self.schema_version, "dataset_id": self.dataset_id,
                "scenario_id": self.scenario_id, "scope_id": self.scope_id,
                "contract_id": self.contract_id, "status": self.status, "k": self.k,
                "n": self.n, "compliance": None if self.compliance is None else fraction(self.compliance),
                "source_status": [{"source_id": s, "status": v} for s, v in self.source_status],
                "reason_code": self.reason_code, "config_id": self.config_id,
                "input_fingerprint": self.input_fingerprint, "target": fraction(self.target),
                "threshold_seconds": fraction(self.threshold_seconds), "role": self.role}

    def to_json(self) -> str:
        return canonical_json(self.to_dict())

    @classmethod
    def from_dict(cls, value: dict) -> "OracleResult":
        names = set(cls.__dataclass_fields__)
        if type(value) is not dict or set(value) != names:
            raise ValidationError("oracle result fields differ")

        def rational(raw, name):
            if type(raw) is not dict or set(raw) != {"numerator", "denominator"}:
                raise ValidationError(f"invalid {name} representation")
            a, b = raw["numerator"], raw["denominator"]
            if type(a) is not int or type(b) is not int or b <= 0:
                raise ValidationError(f"invalid {name} rational integers")
            return Fraction(a, b)

        compliance = None if value["compliance"] is None else rational(value["compliance"], "compliance")
        if type(value["source_status"]) is not list:
            raise ValidationError("source_status must be a list")
        states = []
        for item in value["source_status"]:
            if type(item) is not dict or set(item) != {"source_id", "status"}:
                raise ValidationError("invalid source status entry")
            states.append((item["source_id"], item["status"]))
        result = cls(value["dataset_id"], value["scenario_id"], value["scope_id"],
                     value["contract_id"], value["status"], value["k"], value["n"],
                     compliance, tuple(states), value["reason_code"], value["config_id"],
                     value["input_fingerprint"], rational(value["target"], "target"),
                     rational(value["threshold_seconds"], "threshold"), value["role"], value["schema_version"])
        if result.to_dict() != value:
            raise ValidationError("noncanonical oracle result")
        return result

    def verify_against(self, scope: Scope, observations, contract: SLOContract) -> None:
        """A hash-shaped value alone is not authentication; recompute from trusted inputs."""
        if self != evaluate(scope, observations, contract):
            raise ValidationError("result disagrees with canonical evaluation inputs")


def evaluate(scope: Scope, observations, contract: SLOContract) -> OracleResult:
    if type(scope) is not Scope or type(contract) is not SLOContract:
        raise ValidationError("evaluate requires Scope and SLOContract")
    try:
        rows = tuple(observations)
    except TypeError as exc:
        raise ValidationError("observations must be iterable") from exc
    if scope.role == "reserved":
        raise ValidationError("reserved dataset evaluation is not authorized in Phase 4A-R1")
    if scope.source_states is None and not scope.complete_attestation:
        completeness = "UNKNOWN_COMPLETENESS"
    elif scope.source_states is not None and any(s.status != "complete" for s in scope.source_states):
        completeness = "REQUIRED_SOURCE_INCOMPLETE"
    else:
        completeness = None
    expected = None if scope.source_states is None else {s.source_id: s.status for s in scope.source_states}
    ids = set()
    origins = set()
    for row in rows:
        if type(row) is not Observation:
            raise ValidationError("all rows must be validated Observations")
        if row.role != scope.role:
            raise ValidationError("observation role disagrees with scope role")
        if (row.dataset_id, row.scenario_id, row.scope_id) != (scope.dataset_id, scope.scenario_id, scope.scope_id):
            raise ValidationError("wrong dataset, scenario or scope membership")
        if row.observation_id in ids:
            raise ValidationError("duplicate observation ID in evaluation scope")
        ids.add(row.observation_id)
        if row.provenance in origins:
            raise ValidationError("duplicate raw provenance in evaluation scope")
        origins.add(row.provenance)
        if expected is not None and row.source_id not in expected:
            raise ValidationError("unexpected source ID")
        if expected is not None and expected[row.source_id] == "missing":
            raise ValidationError("missing source has observations")
        if scope.kind == "time_window":
            t = row.timestamp_seconds
            if t is None:
                raise ValidationError("time-window observation missing timestamp")
            if row.timestamp_origin != scope.time_origin:
                raise ValidationError("timestamp and window origins differ")
            if not exact(scope.start_text, scope.time_unit) <= t < exact(scope.end_text, scope.time_unit):
                raise ValidationError("observation outside half-open time window")
    states = tuple(sorted((s.source_id, s.status) for s in scope.source_states)) if scope.source_states is not None else ()
    fp = fingerprint(scope, rows, contract)
    common = (scope.dataset_id, scope.scenario_id, scope.scope_id, contract.contract_id)
    tail = (states, completeness or "COMPLETE", scope.config_id, fp, contract.target, contract.threshold_seconds, scope.role)
    if completeness:
        return OracleResult(*common, "UNDEFINED_INCOMPLETE", None, None, None, *tail)
    n = len(rows)
    if n == 0:
        return OracleResult(*common, "UNDEFINED_EMPTY", 0, 0, None, states, "EMPTY_COMPLETE_SCOPE", scope.config_id, fp, contract.target, contract.threshold_seconds, scope.role)
    k = sum(row.latency_seconds <= contract.threshold_seconds for row in rows)
    q = contract.target
    status = "PASS" if k * q.denominator >= n * q.numerator else "BREACH"
    return OracleResult(*common, status, k, n, Fraction(k, n), states, "COMPLETE", scope.config_id, fp, q, contract.threshold_seconds, scope.role)


def evaluate_many(scope: Scope, observations, contracts) -> tuple[OracleResult, ...]:
    rows = tuple(observations)
    return tuple(evaluate(scope, rows, contract) for contract in contracts)


def evaluate_batch(batch, contracts) -> tuple[tuple[OracleResult, ...], ...]:
    """Required pilot entry point: validate all cohort memberships before evaluating."""
    from .model import validate_batch
    prepared = validate_batch(batch)
    selected = tuple(contracts)
    return tuple(evaluate_many(scope, rows, selected) for scope, rows in prepared)
