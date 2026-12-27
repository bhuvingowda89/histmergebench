"""Validated count snapshots; raw observations enter only encoding functions."""

from dataclasses import dataclass
from fractions import Fraction
import math

from .model import Observation, Scope, ValidationError, exact, ident

SNAPSHOT_VERSION = "phase4bc.v1"
EXP_MIN_POWER = -128
EXP_MAX_POWER = 128


def exp_boundary(index: int, schema: int) -> Fraction:
    """Upper edge as the exact value of a binary64 exp2 result, except exact powers of 2."""
    if type(schema) is not int or schema not in (1, 2, 3, 4) or type(index) is not int:
        raise ValidationError("unsupported exponential schema or index")
    width = 1 << schema
    if not EXP_MIN_POWER * width <= index <= EXP_MAX_POWER * width:
        raise ValidationError("exponential boundary outside supported range")
    if index % width == 0:
        power = index // width
        return Fraction(1 << power) if power >= 0 else Fraction(1, 1 << -power)
    return Fraction.from_float(math.exp2(index / width))


def exp_index(value: Fraction, schema: int) -> int:
    if type(value) is not Fraction or value <= 0:
        raise ValidationError("positive exact latency required")
    lo, hi = EXP_MIN_POWER * (1 << schema), EXP_MAX_POWER * (1 << schema)
    if not exp_boundary(lo, schema) <= value <= exp_boundary(hi, schema):
        raise ValidationError("positive latency outside supported exponential range")
    while lo < hi:
        mid = (lo + hi) // 2
        if value <= exp_boundary(mid, schema):
            hi = mid
        else:
            lo = mid + 1
    return lo


@dataclass(frozen=True)
class Snapshot:
    dataset_id: str
    scenario_id: str
    scope_id: str
    config_id: str
    source_id: str
    family: str  # custom or exponential
    layout: tuple[Fraction, ...] | int
    counts: tuple[int, ...] | tuple[tuple[int, int], ...]
    zero_count: int
    n: int
    sum_seconds: Fraction | None
    provenance_id: str
    component_sources: tuple[str, ...]
    version: str = SNAPSHOT_VERSION

    def __post_init__(self):
        if self.version != SNAPSHOT_VERSION:
            raise ValidationError("unsupported snapshot version")
        for name in ("dataset_id", "scenario_id", "scope_id", "config_id", "source_id", "provenance_id"):
            ident(getattr(self, name), name)
        if type(self.component_sources) is not tuple or not self.component_sources or any(type(s) is not str for s in self.component_sources):
            raise ValidationError("snapshot requires component source IDs")
        if list(self.component_sources) != sorted(set(self.component_sources)):
            raise ValidationError("component source IDs must be unique and sorted")
        if type(self.n) is not int or self.n < 0 or type(self.zero_count) is not int or self.zero_count < 0:
            raise ValidationError("invalid total or zero count")
        if self.sum_seconds is not None and (type(self.sum_seconds) is not Fraction or self.sum_seconds < 0):
            raise ValidationError("invalid exact sum")
        if self.family == "custom":
            if type(self.layout) is not tuple or not self.layout or self.layout[0] != 0 or any(type(b) is not Fraction or b < 0 for b in self.layout):
                raise ValidationError("custom layout must start at exact zero")
            if any(a >= b for a, b in zip(self.layout, self.layout[1:])):
                raise ValidationError("custom boundaries must increase")
            if type(self.counts) is not tuple or len(self.counts) != len(self.layout) + 1 or any(type(c) is not int or c < 0 for c in self.counts):
                raise ValidationError("invalid custom disjoint counts")
            if self.zero_count != self.counts[0]:
                raise ValidationError("custom zero count mismatch")
            if sum(self.counts) != self.n:
                raise ValidationError("custom count conservation failed")
        elif self.family == "exponential":
            if type(self.layout) is not int or self.layout not in (1, 2, 3, 4):
                raise ValidationError("unsupported exponential schema")
            if type(self.counts) is not tuple or any(type(p) is not tuple or len(p) != 2 for p in self.counts):
                raise ValidationError("invalid sparse exponential counts")
            indices = []
            for index, count in self.counts:
                exp_boundary(index, self.layout)
                if type(count) is not int or count <= 0:
                    raise ValidationError("sparse exponential counts must be positive integers")
                indices.append(index)
            if indices != sorted(set(indices)) or self.zero_count + sum(c for _, c in self.counts) != self.n:
                raise ValidationError("exponential count conservation or ordering failed")
        else:
            raise ValidationError("unsupported histogram family")

    @property
    def occupied_bins(self) -> int:
        return sum(c > 0 for c in self.counts) if self.family == "custom" else len(self.counts) + (self.zero_count > 0)

    @property
    def logical_boundaries(self) -> int:
        return len(self.layout) + 1 if self.family == "custom" else len(self.counts) + 1

    def cumulative(self) -> tuple[int, ...]:
        if self.family != "custom":
            raise ValidationError("cumulative custom view requires custom snapshot")
        running = 0
        out = []
        for count in self.counts:
            running += count
            out.append(running)
        return tuple(out)


def custom_from_cumulative(scope: Scope, source_id: str, layout: tuple[Fraction, ...], cumulative: tuple[int, ...], provenance_id: str, sum_seconds=None) -> Snapshot:
    if type(cumulative) is not tuple or any(type(c) is not int or c < 0 for c in cumulative) or len(cumulative) != len(layout) + 1:
        raise ValidationError("invalid cumulative custom counts")
    if any(a > b for a, b in zip(cumulative, cumulative[1:])):
        raise ValidationError("cumulative counts decrease")
    counts = (cumulative[0],) + tuple(b - a for a, b in zip(cumulative, cumulative[1:]))
    return Snapshot(scope.dataset_id, scope.scenario_id, scope.scope_id, scope.config_id, source_id,
                    "custom", layout, counts, counts[0], cumulative[-1], sum_seconds, provenance_id, (source_id,))


def _source_rows(scope: Scope, source_id: str, observations) -> tuple[Observation, ...]:
    if type(scope) is not Scope:
        raise ValidationError("encoder requires Scope")
    if scope.role == "reserved":
        raise ValidationError("reserved dataset encoding is not authorized")
    ident(source_id, "source_id")
    if scope.source_states is None or source_id not in {s.source_id for s in scope.source_states if s.status == "complete"}:
        raise ValidationError("encoder requires an explicitly complete source")
    rows = tuple(observations)
    for row in rows:
        if type(row) is not Observation or (row.dataset_id, row.scenario_id, row.scope_id, row.source_id, row.role) != (scope.dataset_id, scope.scenario_id, scope.scope_id, source_id, scope.role):
            raise ValidationError("encoder row identity or role mismatch")
    if len({r.observation_id for r in rows}) != len(rows) or len({r.provenance for r in rows}) != len(rows):
        raise ValidationError("duplicate source observation")
    return rows


def encode_custom(scope: Scope, source_id: str, observations, layout: tuple[Fraction, ...], provenance_id: str) -> Snapshot:
    rows = _source_rows(scope, source_id, observations)
    # Validate layout before classification, including empty sources.
    blank = Snapshot(scope.dataset_id, scope.scenario_id, scope.scope_id, scope.config_id, source_id,
                     "custom", layout, (0,) * (len(layout) + 1), 0, 0, Fraction(0), provenance_id, (source_id,))
    counts = [0] * len(blank.counts)
    for row in rows:
        value = row.latency_seconds
        if value == 0:
            counts[0] += 1
        else:
            for i, upper in enumerate(layout[1:], 1):
                if value <= upper:
                    counts[i] += 1
                    break
            else:
                counts[-1] += 1
    return Snapshot(scope.dataset_id, scope.scenario_id, scope.scope_id, scope.config_id, source_id,
                    "custom", layout, tuple(counts), counts[0], len(rows),
                    sum((r.latency_seconds for r in rows), Fraction(0)), provenance_id, (source_id,))


def encode_exponential(scope: Scope, source_id: str, observations, schema: int, provenance_id: str) -> Snapshot:
    rows = _source_rows(scope, source_id, observations)
    bins = {}
    zero = 0
    for row in rows:
        value = row.latency_seconds
        if value == 0:
            zero += 1
        else:
            index = exp_index(value, schema)
            bins[index] = bins.get(index, 0) + 1
    return Snapshot(scope.dataset_id, scope.scenario_id, scope.scope_id, scope.config_id, source_id,
                    "exponential", schema, tuple(sorted(bins.items())), zero, len(rows),
                    sum((r.latency_seconds for r in rows), Fraction(0)), provenance_id, (source_id,))


def custom_layout_ms(values) -> tuple[Fraction, ...]:
    return tuple(exact(str(v), "ms", "boundary") for v in values)


CUSTOM_A = custom_layout_ms((0, 10, 25, 50, 75, 100, 150, 200, 300, 450, 600, 1000, 2000, 5000))
CUSTOM_B = custom_layout_ms((0, 10, 25, 50, 75, 125, 150, 250, 300, 450, 750, 1000, 2000, 5000))
ALIGNED = tuple(sorted(set(CUSTOM_A) | {exact(str(v), "ms") for v in (100, 150, 175, 200, 300)}))
