"""Histogram-only point estimates and count-identification bounds."""

from dataclasses import dataclass
from fractions import Fraction
import math

from .histogram import Snapshot, exp_boundary, EXP_MIN_POWER, EXP_MAX_POWER
from .model import SLOContract, ValidationError

POINT_TOLERANCE = 1e-10  # conformance/containment check only; never an SLO decision epsilon


@dataclass(frozen=True)
class Estimate:
    n: int
    point: float | None
    lower_count: int
    upper_count: int
    reason: str

    def __post_init__(self):
        if type(self.n) is not int or self.n < 0 or any(type(x) is not int for x in (self.lower_count, self.upper_count)):
            raise ValidationError("invalid estimate counts")
        if not 0 <= self.lower_count <= self.upper_count <= self.n:
            raise ValidationError("estimate bounds violate count conservation")
        if self.point is not None:
            if type(self.point) is not float or not math.isfinite(self.point) or self.n == 0:
                raise ValidationError("invalid point estimate")
            if not self.lower_count / self.n - POINT_TOLERANCE <= self.point <= self.upper_count / self.n + POINT_TOLERANCE:
                raise ValidationError("point estimate falls outside count bounds")

    @property
    def lower(self) -> Fraction | None:
        return None if self.n == 0 else Fraction(self.lower_count, self.n)

    @property
    def upper(self) -> Fraction | None:
        return None if self.n == 0 else Fraction(self.upper_count, self.n)


def estimate_snapshot(snapshot: Snapshot, contract: SLOContract) -> Estimate:
    if type(snapshot) is not Snapshot or type(contract) is not SLOContract:
        raise ValidationError("estimate requires snapshot and contract")
    n = snapshot.n
    if n == 0:
        return Estimate(0, None, 0, 0, "EMPTY_COMPLETE_SOURCE")
    t = contract.threshold_seconds
    if snapshot.family == "custom":
        edges = snapshot.layout
        counts = snapshot.counts
        if t == 0:
            return Estimate(n, float(Fraction(counts[0], n)), counts[0], counts[0], "EXACT_BOUNDARY")
        running = counts[0]
        for i in range(1, len(edges)):
            upper = edges[i]
            count = counts[i]
            if t == upper:
                total = running + count
                return Estimate(n, float(Fraction(total, n)), total, total, "EXACT_BOUNDARY")
            if t < upper:
                point_count = running + count * float((t - edges[i - 1]) / (upper - edges[i - 1]))
                return Estimate(n, point_count / n, running, running + count,
                                "INTERPOLATED_LINEAR" if count else "EXACT_EMPTY_BIN")
            running += count
        if counts[-1] == 0:
            return Estimate(n, 1.0, n, n, "EXACT_EMPTY_OVERFLOW")
        return Estimate(n, None, running, n, "UNBOUNDED_CUSTOM_OVERFLOW")
    zero = snapshot.zero_count
    if t == 0:
        return Estimate(n, float(Fraction(zero, n)), zero, zero, "EXACT_ZERO")
    schema = snapshot.layout
    lo, hi = EXP_MIN_POWER * (1 << schema), EXP_MAX_POWER * (1 << schema)
    if t < exp_boundary(lo, schema):
        return Estimate(n, float(Fraction(zero, n)), zero, zero, "BELOW_SUPPORTED_POSITIVE_RANGE")
    if t >= exp_boundary(hi, schema):
        return Estimate(n, 1.0, n, n, "ABOVE_SUPPORTED_POSITIVE_RANGE")
    while lo < hi:
        mid = (lo + hi) // 2
        if t <= exp_boundary(mid, schema):
            hi = mid
        else:
            lo = mid + 1
    index = lo
    running = zero + sum(count for i, count in snapshot.counts if i < index)
    count = dict(snapshot.counts).get(index, 0)
    if t == exp_boundary(index, schema):
        total = running + count
        return Estimate(n, float(Fraction(total, n)), total, total, "EXACT_BOUNDARY")
    if count == 0:
        return Estimate(n, float(Fraction(running, n)), running, running, "EXACT_EMPTY_BIN")
    lower_edge = exp_boundary(index - 1, schema)
    upper_edge = exp_boundary(index, schema)
    weight = math.log(float(t / lower_edge)) / math.log(float(upper_edge / lower_edge))
    weight = min(1.0, max(0.0, weight))  # binary64 log guard, not raw-oracle adjustment
    point = (running + count * weight) / n
    return Estimate(n, point, running, running + count, "INTERPOLATED_LOG")


def combine_local(snapshots, contract: SLOContract) -> Estimate:
    items = tuple(snapshots)
    if not items:
        raise ValidationError("local estimate requires sources")
    parts = [estimate_snapshot(s, contract) for s in items]
    n = sum(p.n for p in parts)
    if n == 0:
        return Estimate(0, None, 0, 0, "EMPTY_COMPLETE_SCOPE")
    lower = sum(p.lower_count for p in parts)
    upper = sum(p.upper_count for p in parts)
    if any(p.n > 0 and p.point is None for p in parts):
        return Estimate(n, None, lower, upper, "SOURCE_POINT_UNAVAILABLE")
    point = sum(p.point * p.n for p in parts if p.n > 0) / n
    return Estimate(n, point, lower, upper, "COUNT_WEIGHTED_LOCAL")
