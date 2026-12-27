"""Immutable, versioned benchmark input contracts. All time values are exact seconds."""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import re

SCHEMA_VERSION = "phase4ar1.v2"
UNITS = {"s": Fraction(1), "ms": Fraction(1, 1000), "us": Fraction(1, 1000000)}
DECIMAL = re.compile(r"\+?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?\Z")


class ValidationError(ValueError):
    """Invalid benchmark input. It is never silently filtered."""


def ident(value: str, name: str) -> str:
    if not isinstance(value, str) or not value or value.strip() != value:
        raise ValidationError(f"{name} must be a nonempty trimmed string")
    return value


def exact(text: str, unit: str, name: str = "value") -> Fraction:
    if type(text) is not str or not DECIMAL.fullmatch(text):
        raise ValidationError(f"{name} must be finite nonnegative decimal text")
    if type(unit) is not str or unit not in UNITS:
        raise ValidationError(f"unsupported {name} unit: {unit!r}")
    try:
        value = Fraction(Decimal(text)) * UNITS[unit]
    except (InvalidOperation, OverflowError, ValueError) as exc:
        raise ValidationError(f"invalid {name}") from exc
    if value < 0:
        raise ValidationError(f"{name} must be nonnegative")
    return value


def target(text: str) -> Fraction:
    value = exact(text, "s", "target")
    if value > 1:
        raise ValidationError("target must be in [0,1]")
    return value


@dataclass(frozen=True)
class Observation:
    dataset_id: str
    role: str
    scenario_id: str
    scope_id: str
    observation_id: str
    source_id: str
    latency_text: str
    latency_unit: str
    provenance: str
    source_identity: str = "synthetic_assignment"
    timestamp_text: str | None = None
    timestamp_unit: str | None = None
    timestamp_semantics: str | None = None
    timestamp_origin: str | None = None
    original_source_id: str | None = None
    schema_version: str = SCHEMA_VERSION

    def __post_init__(self):
        if self.schema_version != SCHEMA_VERSION:
            raise ValidationError("unsupported observation schema")
        for name in ("dataset_id", "scenario_id", "scope_id", "observation_id", "source_id", "provenance"):
            ident(getattr(self, name), name)
        if type(self.role) is not str or self.role not in {"synthetic", "exploratory", "reserved"}:
            raise ValidationError("unknown dataset role")
        if type(self.source_identity) is not str or self.source_identity not in {"synthetic_assignment", "real_source"}:
            raise ValidationError("unknown source identity type")
        if self.role == "exploratory":
            ident(self.original_source_id, "original_source_id")
            if self.source_identity == "real_source" and self.source_id != self.original_source_id:
                raise ValidationError("real source ID disagrees with original source ID")
        elif self.original_source_id is not None:
            ident(self.original_source_id, "original_source_id")
        exact(self.latency_text, self.latency_unit, "latency")
        fields = (self.timestamp_text, self.timestamp_unit, self.timestamp_semantics, self.timestamp_origin)
        if any(v is not None for v in fields):
            if not all(v is not None for v in fields):
                raise ValidationError("timestamp text, unit, semantics and origin are all required")
            if self.timestamp_semantics != "event_time":
                raise ValidationError("only event_time timestamps are supported")
            ident(self.timestamp_origin, "timestamp_origin")
            exact(self.timestamp_text, self.timestamp_unit, "timestamp")

    @property
    def latency_seconds(self) -> Fraction:
        return exact(self.latency_text, self.latency_unit, "latency")

    @property
    def timestamp_seconds(self) -> Fraction | None:
        return None if self.timestamp_text is None else exact(self.timestamp_text, self.timestamp_unit, "timestamp")


@dataclass(frozen=True)
class SourceState:
    source_id: str
    status: str  # complete, incomplete, missing

    def __post_init__(self):
        ident(self.source_id, "source_id")
        if type(self.status) is not str or self.status not in {"complete", "incomplete", "missing"}:
            raise ValidationError("source status must be complete, incomplete or missing")


@dataclass(frozen=True)
class Scope:
    dataset_id: str
    scenario_id: str
    scope_id: str
    kind: str  # file_order or time_window
    source_states: tuple[SourceState, ...] | None = None
    complete_attestation: bool = False
    start_text: str | None = None
    end_text: str | None = None
    time_unit: str | None = None
    time_origin: str | None = None
    config_id: str = "default"
    role: str = "synthetic"
    schema_version: str = SCHEMA_VERSION

    def __post_init__(self):
        if self.schema_version != SCHEMA_VERSION:
            raise ValidationError("unsupported scope schema")
        for name in ("dataset_id", "scenario_id", "scope_id", "config_id"):
            ident(getattr(self, name), name)
        if type(self.role) is not str or self.role not in {"synthetic", "exploratory", "reserved"}:
            raise ValidationError("unknown scope dataset role")
        if type(self.complete_attestation) is not bool:
            raise ValidationError("complete_attestation must be bool")
        if type(self.kind) is not str or self.kind not in {"file_order", "time_window"}:
            raise ValidationError("unknown scope kind")
        if self.source_states is not None:
            if self.complete_attestation:
                raise ValidationError("complete_attestation applies only without source_states")
            if type(self.source_states) is not tuple:
                raise ValidationError("source_states must be a tuple")
            if any(type(s) is not SourceState for s in self.source_states):
                raise ValidationError("source_states must contain SourceState objects")
            ids = [s.source_id for s in self.source_states]
            if len(ids) != len(set(ids)):
                raise ValidationError("duplicate expected source")
        if self.kind == "time_window":
            if None in (self.start_text, self.end_text, self.time_unit, self.time_origin):
                raise ValidationError("time_window requires start, end, unit and origin")
            ident(self.time_origin, "time_origin")
            if exact(self.start_text, self.time_unit, "start") >= exact(self.end_text, self.time_unit, "end"):
                raise ValidationError("time window must have start < end")
        elif any(v is not None for v in (self.start_text, self.end_text, self.time_unit, self.time_origin)):
            raise ValidationError("file_order scope cannot have window bounds")


@dataclass(frozen=True)
class SLOContract:
    contract_id: str
    threshold_text: str
    threshold_unit: str
    target_text: str
    schema_version: str = SCHEMA_VERSION

    def __post_init__(self):
        if self.schema_version != SCHEMA_VERSION:
            raise ValidationError("unsupported contract schema")
        ident(self.contract_id, "contract_id")
        exact(self.threshold_text, self.threshold_unit, "threshold")
        target(self.target_text)

    @property
    def threshold_seconds(self) -> Fraction:
        return exact(self.threshold_text, self.threshold_unit, "threshold")

    @property
    def target(self) -> Fraction:
        return target(self.target_text)


def exploratory_grid() -> tuple[SLOContract, ...]:
    return tuple(SLOContract(f"t{t}ms_q{q}", str(t), "ms", q)
                 for t in (100, 150, 175, 200, 300) for q in ("0.95", "0.99"))


def validate_disjoint(scopes: tuple[Scope, ...]) -> None:
    """Check a set of pilot cohorts for duplicate identity and overlapping windows."""
    if any(type(scope) is not Scope for scope in scopes):
        raise ValidationError("all cohort entries must be Scope objects")
    seen = set()
    for scope in scopes:
        key = (scope.dataset_id, scope.scenario_id, scope.scope_id)
        if key in seen:
            raise ValidationError("duplicate scope identity")
        seen.add(key)
    for i, a in enumerate(scopes):
        for b in scopes[i + 1:]:
            if (a.dataset_id, a.scenario_id) != (b.dataset_id, b.scenario_id):
                continue
            if a.kind == b.kind == "time_window":
                if a.time_origin != b.time_origin:
                    raise ValidationError("time window origins differ")
                if max(exact(a.start_text, a.time_unit), exact(b.start_text, b.time_unit)) < min(exact(a.end_text, a.time_unit), exact(b.end_text, b.time_unit)):
                    raise ValidationError("overlapping time windows")


def validate_batch(batch) -> tuple[tuple[Scope, tuple[Observation, ...]], ...]:
    """Validate pilot cohort membership and raw identity before any batch result is used."""
    try:
        items = tuple(batch)
    except TypeError as exc:
        raise ValidationError("batch must be iterable") from exc
    if any(type(item) is not tuple or len(item) != 2 for item in items):
        raise ValidationError("batch entries must be (Scope, observations) pairs")
    validate_disjoint(tuple(item[0] for item in items))
    from .oracle import evaluate
    check = SLOContract("membership-check", "0", "s", "0")
    prepared = []
    seen_request = set()
    seen_origin = set()
    dataset_roles = {}
    for scope, raw in items:
        prior_role = dataset_roles.setdefault(scope.dataset_id, scope.role)
        if prior_role != scope.role:
            raise ValidationError("dataset role differs across batch cohorts")
        incomplete = scope.source_states is None and not scope.complete_attestation or (
            scope.source_states is not None and any(s.status != "complete" for s in scope.source_states))
        if raw is None:
            if not incomplete:
                raise ValidationError("complete cohort input is missing")
            rows = ()
        else:
            try:
                rows = tuple(raw)
            except TypeError as exc:
                raise ValidationError("cohort observations must be iterable") from exc
        evaluate(scope, rows, check)
        for row in rows:
            identity = (scope.dataset_id, scope.scenario_id, row.observation_id)
            origin = (scope.dataset_id, scope.scenario_id, row.provenance)
            if identity in seen_request:
                raise ValidationError("request ID repeated across cohorts")
            if origin in seen_origin:
                raise ValidationError("raw provenance repeated across cohorts")
            seen_request.add(identity)
            seen_origin.add(origin)
        prepared.append((scope, rows))
    return tuple(prepared)
